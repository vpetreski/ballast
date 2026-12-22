//! The least a gateway can be: it speaks `gateway.v1` over mutual TLS, remembers what it heard and confirms on demand.
//!
//! It is written from the contract alone, not from the real gateway, so that the two sides are checked against the
//! same page and not against each other.

mod keys;

use std::{
    collections::{BTreeMap, HashMap},
    error::Error,
    fs,
    net::SocketAddr,
    path::Path,
    sync::{Arc, Mutex, MutexGuard, PoisonError},
};

use contracts::{
    common::Signed,
    device::{CommandAck, DeviceState, Evidence, MeterReading, Reading},
    dispatch::{Command, CommandKind, DroopCurve},
    gateway::{
        ConnectRequest, ConnectResponse, Durable, Hello, SlowDown,
        connect_request::Frame as Content,
        connect_response::Frame as Answer,
        device_gateway_service_server::{DeviceGatewayService, DeviceGatewayServiceServer},
    },
};
use ed25519_dalek::{Signature, Signer, SigningKey, VerifyingKey};
use prost::Message;
use tokio::{net::TcpListener, sync::mpsc, task::JoinHandle};
use tokio_stream::{
    Stream, StreamExt,
    wrappers::{TcpListenerStream, UnboundedReceiverStream},
};
use tonic::{
    Request, Response, Status, Streaming,
    transport::{Certificate, Identity, Server, ServerTlsConfig},
};

pub use keys::provision;

type Outgoing = mpsc::UnboundedSender<Result<ConnectResponse, Status>>;

/// Everything heard so far, repetitions included.
#[derive(Clone, Debug, Default)]
#[allow(missing_docs)]
pub struct Heard {
    pub hellos: Vec<Hello>,
    pub readings: Vec<Reading>,
    pub states: Vec<DeviceState>,
    pub acks: Vec<CommandAck>,
    pub evidence: Vec<Evidence>,
    pub meters: Vec<MeterReading>,
    /// How often each message id arrived, live readings aside.
    pub arrivals: BTreeMap<String, usize>,
    /// What broke the contract. Always empty with a correct edge.
    pub complaints: Vec<String>,
}

#[derive(Default)]
struct Inside {
    heard: Heard,
    confirming: bool,
    /// The open streams, by concentrator.
    streams: HashMap<String, (Outgoing, Vec<String>)>,
}

/// A running fake gateway.
#[derive(Clone)]
pub struct FakeGateway {
    inside: Arc<Mutex<Inside>>,
    dispatch: Arc<SigningKey>,
    public: Arc<HashMap<String, VerifyingKey>>,
    server: Arc<Mutex<Option<JoinHandle<()>>>>,
}

impl FakeGateway {
    /// Serves on `address` with the keys below `keys`, confirming everything.
    ///
    /// # Errors
    /// When the keys are not there or the address is taken.
    pub async fn start(keys: &Path, address: &str) -> Result<(Self, SocketAddr), Box<dyn Error>> {
        let mut seed = [0; 32];
        hex::decode_to_slice(fs::read_to_string(keys.join("dispatch/signing.key"))?.trim(), &mut seed)?;
        let mut public = HashMap::new();
        for row in fs::read_to_string(keys.join("public/keys.csv"))?.lines() {
            let (id, key) = row.split_once(',').ok_or("keys.csv: no comma")?;
            let mut raw = [0; 32];
            hex::decode_to_slice(key, &mut raw)?;
            public.insert(id.to_owned(), VerifyingKey::from_bytes(&raw)?);
        }
        let gateway = Self {
            inside: Arc::new(Mutex::new(Inside {
                confirming: true,
                ..Inside::default()
            })),
            dispatch: Arc::new(SigningKey::from_bytes(&seed)),
            public: Arc::new(public),
            server: Arc::default(),
        };
        let address = gateway.listen(keys, address).await?;
        Ok((gateway, address))
    }

    /// Listens again after `die`, remembering what was heard before.
    ///
    /// # Errors
    /// When the keys are not there or the address is taken.
    pub async fn listen(&self, keys: &Path, address: &str) -> Result<SocketAddr, Box<dyn Error>> {
        let pem = |path: &str| fs::read_to_string(keys.join(path));
        let tls = ServerTlsConfig::new()
            .identity(Identity::from_pem(
                pem("gateway/server.crt")?,
                pem("gateway/server.key")?,
            ))
            .client_ca_root(Certificate::from_pem(pem("public/ca.crt")?));
        let listener = TcpListener::bind(address).await?;
        let address = listener.local_addr()?;
        let serving = Server::builder()
            .tls_config(tls)?
            .add_service(DeviceGatewayServiceServer::new(self.clone()))
            .serve_with_incoming(TcpListenerStream::new(listener));
        let task = tokio::spawn(async move { drop(serving.await) });
        *lock(&self.server) = Some(task);
        Ok(address)
    }

    /// Stops listening and breaks every stream, as a killed gateway would.
    pub fn die(&self) {
        if let Some(server) = lock(&self.server).take() {
            server.abort();
        }
        for (_, (stream, _)) in lock(&self.inside).streams.drain() {
            drop(stream.send(Err(Status::unavailable("gone"))));
        }
    }

    /// Whether arrivals are confirmed from now on.
    pub fn confirm(&self, confirming: bool) {
        lock(&self.inside).confirming = confirming;
    }

    /// A copy of everything heard.
    #[must_use]
    pub fn heard(&self) -> Heard {
        lock(&self.inside).heard.clone()
    }

    /// Everything heard since the last call, which is then forgotten.
    #[must_use]
    pub fn take(&self) -> Heard {
        std::mem::take(&mut lock(&self.inside).heard)
    }

    /// Signs an order as dispatch would.
    #[must_use]
    pub fn sign(&self, order: &Command) -> Signed {
        let payload = order.encode_to_vec();
        Signed {
            meta: order.meta.clone(),
            device_id: order.device_id.clone(),
            key_id: "dispatch".to_owned(),
            signature: self.dispatch.sign(&payload).to_bytes().to_vec(),
            payload,
        }
    }

    /// Hands an envelope to the stream its home is behind. False if that home is not connected.
    #[must_use]
    pub fn deliver(&self, order: Signed) -> bool {
        let inside = lock(&self.inside);
        let stream = inside
            .streams
            .values()
            .find(|(_, homes)| homes.contains(&order.device_id));
        stream.is_some_and(|(stream, _)| say(stream, Answer::Command(order)))
    }

    /// Asks every concentrator for fewer readings.
    pub fn slow_down(&self, min_interval_ms: i32) {
        for (stream, _) in lock(&self.inside).streams.values() {
            say(stream, Answer::SlowDown(SlowDown { min_interval_ms }));
        }
    }

    fn hear(&self, content: Content, stream: &Outgoing) {
        let mut inside = lock(&self.inside);
        let heard = &mut inside.heard;
        let meta = match content {
            Content::Hello(hello) => {
                heard.hellos.push(hello.clone());
                inside
                    .streams
                    .insert(hello.concentrator_id, (stream.clone(), hello.device_ids));
                return;
            }
            Content::Reading(reading) => {
                heard.readings.push(reading);
                return;
            }
            Content::State(state) => {
                heard.states.push(state.clone());
                state.meta
            }
            Content::Ack(ack) => {
                heard.acks.push(ack.clone());
                ack.meta
            }
            Content::Evidence(envelope) => {
                let evidence: Evidence = self.open(&envelope, "device", &mut heard.complaints);
                heard.evidence.push(evidence);
                envelope.meta
            }
            Content::Meter(envelope) => {
                let reading: MeterReading = self.open(&envelope, "meter", &mut heard.complaints);
                heard.meters.push(reading);
                envelope.meta
            }
        };
        let id = meta.unwrap_or_default().message_id;
        *heard.arrivals.entry(id.clone()).or_default() += 1;
        if inside.confirming {
            say(stream, Answer::Durable(Durable { message_ids: vec![id] }));
        }
    }

    fn open<M: Message + Default>(&self, envelope: &Signed, who: &str, complaints: &mut Vec<String>) -> M {
        let expected = format!("{who}:{}", envelope.device_id);
        let proven = envelope.key_id == expected
            && self.public.get(&expected).is_some_and(|key| {
                Signature::from_slice(&envelope.signature)
                    .is_ok_and(|s| key.verify_strict(&envelope.payload, &s).is_ok())
            });
        if !proven {
            complaints.push(format!("{expected} did not sign what came as {}", envelope.key_id));
        }
        M::decode(envelope.payload.as_slice()).unwrap_or_else(|e| {
            complaints.push(format!("{expected}: {e}"));
            M::default()
        })
    }
}

/// An order to hold the scenario's curve for four hours.
#[must_use]
pub fn arm(device_id: &str, epoch: i64, version: i64) -> Command {
    Command {
        device_id: device_id.to_owned(),
        award_id: "award-1".to_owned(),
        kind: CommandKind::Arm.into(),
        epoch,
        version,
        until_us: 4 * 3_600_000_000,
        curve: Some(DroopCurve {
            nominal_uhz: 50_000_000,
            deadband_uhz: 15_000,
            full_at_uhz: 500_000,
            power_limit_w: 4000,
        }),
        ..Command::default()
    }
}

fn say(stream: &Outgoing, frame: Answer) -> bool {
    stream.send(Ok(ConnectResponse { frame: Some(frame) })).is_ok()
}

fn lock<T>(of: &Mutex<T>) -> MutexGuard<'_, T> {
    of.lock().unwrap_or_else(PoisonError::into_inner)
}

#[tonic::async_trait]
impl DeviceGatewayService for FakeGateway {
    type ConnectStream = std::pin::Pin<Box<dyn Stream<Item = Result<ConnectResponse, Status>> + Send>>;

    async fn connect(
        &self,
        request: Request<Streaming<ConnectRequest>>,
    ) -> Result<Response<Self::ConnectStream>, Status> {
        let mut incoming = request.into_inner();
        let (stream, mut answers) = mpsc::unbounded_channel();
        let gateway = self.clone();
        tokio::spawn(async move {
            while let Some(Ok(request)) = incoming.next().await {
                match request.frame {
                    Some(content) => gateway.hear(content, &stream),
                    None => lock(&gateway.inside)
                        .heard
                        .complaints
                        .push("a frame without content".to_owned()),
                }
            }
        });
        // Like a Go server, send no headers before there is something to say. A client that waits for them hangs here.
        let first = answers
            .recv()
            .await
            .ok_or_else(|| Status::unavailable("the stream ended"))?;
        Ok(Response::new(Box::pin(
            tokio_stream::once(first).chain(UnboundedReceiverStream::new(answers)),
        )))
    }
}

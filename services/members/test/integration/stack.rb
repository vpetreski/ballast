# frozen_string_literal: true

require "json"
require "net/http"
require "rdkafka"

require "members/database"
require "messages"

# Kafka, PostgreSQL and the service as a process of its own, for the tests to break.
class Stack
  SERVICE = [RbConfig.ruby, "bin/members"].freeze
  # The half that writes, without the web server: two of them fit on one machine.
  WRITER = [RbConfig.ruby, "-Ilib", "-rmembers/projector", "-e", "Members::Projector.new.run"].freeze

  def initialize
    @kafka = { "bootstrap.servers": ENV.fetch("KAFKA_BROKERS", "kafka:9092") }
    @running = []
  end

  # An empty database, so that the service starts from offset zero.
  def reset = sql("set client_min_messages = warning; drop schema public cascade; create schema public")

  def start(command = SERVICE)
    pid = Process.spawn(*command, out: ["log/integration.log", "a"], err: %i[child out])
    @running << pid
    pid
  end

  def signal(name, pid)
    Process.kill(name, pid)
    @running.delete(pid)
    Process.wait2(pid).last
  end

  def stop = @running.dup.each { signal("KILL", it) }

  def publish(records) = send_all(records.map { [Messages.topic(it), Messages.key(it), Messages.encode(it)] })

  # Bytes in any topic, whatever they are.
  def send_raw(payloads, random) = send_all(payloads.map { [Members::Decoder::TOPICS.sample(random:), random.hex(4), it] })

  def get(path)
    response = Net::HTTP.get_response("127.0.0.1", path, 7490)
    [response.code.to_i, response.body.force_encoding("UTF-8")]
  end

  # How far the database is, in messages. The tables may not exist yet.
  def position
    sql("select coalesce(sum(next_offset), 0)::bigint from offsets").getvalue(0, 0)
  rescue PG::UndefinedTable
    0
  end

  def finish = @finish ||= ends.sum
  def finished? = position == finish

  def disconnect = sql("select pg_terminate_backend(pid) from pg_stat_activity where application_name = 'members'")
  # { payload => reason }
  def rejected = sql("select payload, reason from rejected").values.to_h

  def wait_for(what, seconds: 60)
    deadline = now + seconds
    until yield
      raise "#{what} did not happen in #{seconds} s, see log/integration.log" if now > deadline

      sleep(0.02)
    end
  end

  def ready = wait_for("a healthy service") { get("/healthz").first == 200 rescue false } # rubocop:disable Style/RescueModifier
  def now = Process.clock_gettime(Process::CLOCK_MONOTONIC)

  private

  def send_all(messages)
    @finish = nil
    producer = Rdkafka::Config.new(@kafka).producer
    messages.each_slice(50_000) do |some| # the producer refuses more than 100,000 at a time
      some.map { |topic, key, payload| producer.produce(topic:, key:, payload:) }.each(&:wait)
    end
  ensure
    producer&.close
  end

  def ends
    consumer = Rdkafka::Config.new(@kafka.merge("group.id": "test")).consumer
    Members::Decoder::TOPICS.flat_map do |topic|
      count = consumer.metadata(topic).topics.first.fetch(:partition_count)
      Array.new(count) { consumer.query_watermark_offsets(topic, it).last }
    end
  ensure
    consumer&.close
  end

  def sql(text)
    connection = Members::Database.connect
    connection.exec("set application_name = 'test'")
    connection.exec(text)
  ensure
    connection&.close
  end
end

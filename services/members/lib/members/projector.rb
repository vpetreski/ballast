# frozen_string_literal: true

require "rdkafka"

require_relative "clock"
require_relative "database"
require_relative "log"
require_relative "projection"
require_relative "telemetry"

Rdkafka::Config.logger = Members::LOG

module Members
  # Copies the topics into the database, one transaction per batch. The offsets are rows of the same transaction, so a crash
  # at any moment loses nothing and doubles nothing. Kafka's own group offsets are not used.
  class Projector
    BATCH = 500
    POLL_MS = 200
    CONSUMER = {
      "bootstrap.servers": ENV.fetch("KAFKA_BROKERS", "kafka:9092"), "group.id": "members", "client.id": "members",
      "enable.auto.commit": false, "auto.offset.reset": "earliest", "enable.partition.eof": true,
      "queued.max.messages.kbytes": 8192
    }.freeze

    def initialize
      @stopping = false
      @caught_up = false
      @beat = nil
    end

    # Safe to call from a signal handler.
    def stop = @stopping = true

    # Runs until told to stop. Whatever breaks, the way back is the same as the way in: read the offsets and continue there.
    def run
      until @stopping
        begin
          session
        rescue PG::Error, Rdkafka::RdkafkaError => e
          LOG.error(msg: "the projection stopped and will continue", error: e.message.strip)
          pause
        end
      end
    end

    # It has read everything that was there, it is still running, and Kafka answers.
    def ready?
      consumer = @consumer
      beat = @beat
      return false unless @caught_up && consumer && beat && Clock.monotonic - beat < 30

      consumer.query_watermark_offsets(Decoder::TOPICS.fetch(0), 0, 1000)
      true
    rescue Rdkafka::BaseError
      false
    end

    private

    def session
      @caught_up = false
      closing(Database.connect) do |connection|
        projection = Projection.new(connection)
        pause until @stopping || projection.claim
        closing(Rdkafka::Config.new(CONSUMER).consumer) do |consumer|
          @consumer = consumer
          follow(consumer, projection, assign(consumer, projection.offsets))
        end
      end
    end

    def closing(resource)
      yield resource
    ensure
      resource.close
    end

    # Every partition of every topic, each from where the database says. Returns how many there are.
    def assign(consumer, offsets)
      list = Rdkafka::Consumer::TopicPartitionList.new
      Decoder::TOPICS.each do |topic|
        count = consumer.metadata(topic).topics.first.fetch(:partition_count)
        list.add_topic_and_partitions_with_offsets(topic, (0...count).to_h { [it, offsets.fetch([topic, it], 0)] })
      end
      consumer.assign(list)
      LOG.info(msg: "projecting", partitions: list.count, messages_before: offsets.values.sum)
      list.count
    end

    def follow(consumer, projection, partitions)
      until @stopping
        batch = consumer.poll_batch(POLL_MS, max_items: BATCH)
        messages = batch.grep(Rdkafka::Consumer::Message)
        project(projection, messages) if messages.any?
        partitions -= ends(batch.grep(Rdkafka::RdkafkaError))
        caught_up if partitions <= 0 && messages.empty?
        @beat = Clock.monotonic
      end
    end

    # The end of a partition comes as an "error" too, once it is reached.
    def ends(errors) = errors.count { it.is_partition_eof? || raise(it) }

    def project(projection, messages)
      rejected = Telemetry.batch(messages) do
        projection.transaction do
          newest = messages.reverse.uniq { [it.topic, it.partition] }
          newest.each { projection.advance(it.topic, it.partition, it.offset + 1) }
          messages.count { !keep(projection, it) }
        end
      end
      Telemetry.count("kept", messages.size - rejected)
      Telemetry.count("rejected", rejected)
    end

    def keep(projection, message)
      projection.keep(Decoder.decode(message.topic, message.payload))
      true
    rescue Unusable => e
      LOG.warn(msg: "message rejected", reason: e.message, topic: message.topic, partition: message.partition,
               offset: message.offset)
      projection.reject(message, e.message)
      false
    end

    def caught_up
      LOG.info(msg: "caught up") unless @caught_up
      @caught_up = true
    end

    def pause = sleep(1)
  end
end

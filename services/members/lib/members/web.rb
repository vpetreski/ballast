# frozen_string_literal: true

require "json"
require "rack"

require_relative "decoder"
require_relative "log"
require_relative "page"
require_relative "reader"
require_relative "telemetry"

module Members
  # Three questions and their answers. Reads only.
  class Web
    PUBLIC = File.expand_path("../../public", __dir__)
    HTML = { "content-type" => "text/html; charset=utf-8" }.freeze
    JSON_TYPE = { "content-type" => "application/json" }.freeze
    HEADERS = {
      "content-security-policy" => "default-src 'none'; style-src 'self'; font-src 'self'; img-src 'self'; " \
                                   "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
      "x-content-type-options" => "nosniff", "referrer-policy" => "no-referrer", "cache-control" => "no-store"
    }.freeze

    def initialize(reader, projector)
      @reader = reader
      @projector = projector
      @files = Rack::Files.new(PUBLIC, { "cache-control" => "public, max-age=3600" })
    end

    def call(env)
      status, headers, body = answer(env)
      [status, HEADERS.merge(headers), env["REQUEST_METHOD"] == "HEAD" ? [] : body]
    end

    # For what nobody expected. Without this Puma would send the backtrace to the reader.
    def self.broken(error)
      LOG.error(msg: "a request failed", error: error.full_message(highlight: false))
      [500, JSON_TYPE, [JSON.generate(error: "something went wrong here")]]
    end

    private

    def answer(env)
      return json(405, error: "this service only answers questions") unless %w[GET HEAD].include?(env["REQUEST_METHOD"])

      case env["PATH_INFO"].split("/", -1).drop(1)
      in ["healthz"] then health
      in ["v1", "statements", Decoder::ID => device] then Telemetry.request(env, "/v1/statements/{device}") { data(device) }
      in ["statements", Decoder::ID => device] then Telemetry.request(env, "/statements/{device}") { page(device) }
      in ["assets", name] then @files.call(env.merge("PATH_INFO" => "/#{name}"))
      else json(404, error: "nothing here")
      end
    end

    def health
      rejected = @reader.rejected
      ready = @projector.ready?
      json(ready ? 200 : 503, status: ready ? "ok" : "starting", service: "members", rejected_messages: rejected)
    rescue PG::Error, ConnectionPool::TimeoutError
      json(503, status: "no database", service: "members")
    end

    def data(device)
      statement = @reader.statement(device)
      statement.empty? ? json(404, error: "no statement yet") : json(200, **statement.to_h)
    rescue PG::Error, ConnectionPool::TimeoutError => e
      LOG.error(msg: "the database does not answer", error: e.message.strip)
      json(503, error: "the records cannot be reached")
    end

    def page(device)
      statement = @reader.statement(device)
      return [404, HTML, [Page.missing(device)]] if statement.empty?

      [200, HTML, [Page.of(statement)]]
    rescue PG::Error, ConnectionPool::TimeoutError => e
      LOG.error(msg: "the database does not answer", error: e.message.strip)
      [503, HTML, [Page.unavailable(device)]]
    end

    def json(status, **body) = [status, JSON_TYPE, [JSON.generate(body)]]
  end
end

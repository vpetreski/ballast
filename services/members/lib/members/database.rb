# frozen_string_literal: true

require "pg"

module Members
  # Connections and migrations.
  module Database
    MIGRATIONS = File.expand_path("../../db/migrations", __dir__)
    MIGRATION_LOCK = 7490

    module_function

    def connect
      PG.connect(
        host: "postgres", dbname: "members", user: "members", password: ENV.fetch("MEMBERS_DB_PASSWORD"),
        connect_timeout: 5, options: "-c statement_timeout=30s", application_name: "members"
      ).tap { it.type_map_for_results = PG::BasicTypeMapForResults.new(it) }
    end

    # Applies what is new, in the order of the file names. All of it or nothing.
    def migrate(connection)
      connection.transaction do
        connection.exec_params("select pg_advisory_xact_lock($1)", [MIGRATION_LOCK])
        connection.exec("set local client_min_messages = warning")
        connection.exec("create table if not exists migrations (name text primary key)")
        done = connection.exec("select name from migrations").column_values(0)
        Dir.children(MIGRATIONS).sort.difference(done).each do |name|
          connection.exec(File.read(File.join(MIGRATIONS, name)))
          connection.exec_params("insert into migrations values ($1)", [name])
        end
      end
    end
  end
end

# frozen_string_literal: true

require "erubi"

require_relative "island_time"
require_relative "statement"

module Members
  # The statement in plain words. The templates escape everything they print.
  class Page
    VIEWS = File.expand_path("../../views", __dir__)
    LAMP_W = 10

    LABELS = { availability: "Standing ready", utilisation: "Energy", penalty: "Missing energy", fee: "Our fee",
               reversal: "Cancels an entry that has not arrived here yet" }.freeze
    VERDICTS = {
      delivered: "Your battery saw it by itself and answered as agreed. Its own record and your meter, a separate device, " \
                 "tell the same story.",
      short: "Your battery answered, but gave less than agreed. You are paid for what it gave. What was missing costs one and " \
             "a half times what it would have earned.",
      absent: "We did not get proof in time. We need two: your battery’s own record and your meter’s reading. Without both, " \
              "no energy is paid, and the payment for standing ready in this period is taken back.",
      disputed: "Your battery’s record and your meter are too far apart, so nobody can say yet what really happened. Until " \
                "that is settled the money is set aside: for the energy your meter counted, at most 5 % more than agreed, " \
                "and for standing ready."
    }.freeze

    def self.template(name)
      source = File.read(File.join(VIEWS, "#{name}.erb"))
      class_eval("def #{name} = begin; #{Erubi::Engine.new(source, escape: true, trim: true).src}; end", __FILE__, __LINE__)
    end
    %i[layout statement missing unavailable entries].each { template(it) }

    def self.of(statement) = new(statement).render(:statement)
    def self.missing(device_id) = new(Statement.new(device_id:, postings: [])).render(:missing)
    def self.unavailable(device_id) = new(Statement.new(device_id:, postings: [])).render(:unavailable)

    def initialize(statement)
      @statement = statement
      @device_id = statement.device_id
    end

    def render(view)
      @content = send(view)
      layout
    end

    private

    def headline
      total = @statement.total
      return "Nothing has been paid out so far" if total.zero?

      total.negative? ? "You owe #{total.abs}" : "Your battery earned #{total}"
    end

    # Every posting is in exactly one of these sums, so they add up to the total.
    def summary
      paid = @statement.paid
      standing = LABELS.keys.flat_map { |kind| paid.standing.select { it.kind == kind } }
      rows = standing.group_by { label(it) }.transform_values { paid.sum(it) }
      changed = paid.postings - paid.standing
      rows["Corrections"] = paid.sum(changed) if changed.any?
      rows
    end

    def label(posting)
      return "Taken back, because proof was missing" if posting.kind == :penalty && posting.event_id.nil?

      LABELS.fetch(posting.kind)
    end

    def sum(calculation)
      calculation.factors.one? ? "all of #{calculation}" : "#{calculation} = #{calculation.result.digits}"
    end

    # The postings of one account in one section, as a table that adds up to its last row.
    def table(section, account, name)
      return "" if account.empty?

      @section = section
      @account = account
      @name = name
      entries
    end

    # [what, how much of the longest, joules]. An absent home has no measurement: its zeros mean that nothing came.
    def energies(delivery)
      return [] if delivery.nil? || delivery.verdict == :absent

      rows = { "Agreed" => delivery.owed_j, "Your battery’s record" => delivery.evidence_j, "Your meter" => delivery.metered_j,
               (delivery.disputed? ? "Set aside for" : "Paid for") => delivery.paid_j }
      most = [rows.values.max, 1].max
      rows.map { |name, joules| [name, (joules * 1000 / most)/10r, joules] }
    end

    def kwh(joules) = Decimal.exact(Rational(joules, Tariff::JOULES_PER_KWH).round(3), places: 3)
    def lamp(joules) = IslandTime.duration(joules / LAMP_W * 1_000_000)
    def hertz(microhertz) = Decimal.exact(Rational(microhertz, 1_000_000).round(3))
    def kilowatts(watts) = Decimal.exact(Rational(watts, 1000))
  end
end

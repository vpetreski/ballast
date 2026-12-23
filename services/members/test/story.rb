# frozen_string_literal: true

$LOAD_PATH.unshift File.expand_path("../lib", __dir__), __dir__

require "ledger"
require "members/statement"

# What the tests are about: an island of a few homes, and what is known about each of them.
module Story
  HOUR = 3_600_000_000

  module_function

  def award(**changes)
    Members::Award.new(message_id: "award-1", award_id: "award-1", period_start_us: 0, period_end_us: 4 * HOUR,
                       awarded_w: 16_000, availability_micros_per_mw_h: 12_000_000, utilisation_micros_per_mwh: 180_000_000,
                       currency: "ISL").with(**changes)
  end

  # The four homes of the worked example in services/ledger/README.md.
  def homes
    [
      home("home-1", :delivered, 100_000), home("home-2", :short, 40_000), home("home-3", :absent, 0),
      home("home-4", :disputed, 0, evidence: 120_000, metered: 70_000)
    ]
  end

  def home(device, verdict, accepted, evidence: accepted, metered: accepted, owed: 100_000)
    Ledger::Home.new(device:, verdict:, owed:, evidence:, metered:, accepted:)
  end

  def grid_event(event_id = "event-1", at_us: 5_000_000)
    Members::GridEvent.new(event_id:, opened_at_us: at_us, closed_at_us: at_us + 81_000_000, nadir_uhz: 49_622_000)
  end

  # What members would read from its tables for this home.
  def statement(device_id, ledger, awards, postings: ledger.postings, manifests: ledger.manifests, grid_events: [])
    entries = postings.group_by(&:entry_id).select { |_, sides| sides.sum { it.money.micros }.zero? }
    Members::Statement.new(
      device_id:, awards:, grid_events:,
      postings: postings.select { ["member:#{device_id}", "held:#{device_id}"].include?(it.account_id) },
      deliveries: ledger.deliveries.select { it.device_id == device_id }, manifests:,
      shares: entries.select { |_, sides| sides.first.kind == :availability }.transform_values { it.size - 1 }
    )
  end

  Island = Data.define(:award, :ledger, :devices, :grid_events) do
    def statement(device, **) = Story.statement(device, ledger, [award], grid_events:, **)
    def records = [award, *grid_events, *ledger.deliveries, *ledger.manifests, *ledger.postings]
  end

  # A random island: any number of homes, odd prices and energies, several events, some of them corrected.
  def random(random, prefix: "")
    award = award(award_id: "#{prefix}award", message_id: "#{prefix}award", awarded_w: random.rand(1000..60_000_000),
                  availability_micros_per_mw_h: [0, random.rand(1_000_000..90_000_000)].sample(random:),
                  utilisation_micros_per_mwh: random.rand(0..900_000_000), period_end_us: random.rand((HOUR / 60)..(9 * HOUR)))
    ledger = Ledger.new(award)
    devices = Array.new(random.rand(1..7)) { "#{prefix}home-#{it}" }
    grid_events = Array.new(random.rand(1..3)) { grid_event("#{prefix}event-#{it}", at_us: it * HOUR) }
    grid_events.each do |event|
      random.rand(1..3).times do
        homes = devices.map { random_home(it, random) }
        ledger.settle(event.event_id, homes, at_us: event.closed_at_us, armed_w: random.rand(0..(award.awarded_w * 2)))
      end
      ledger.confuse(event.event_id) if random.rand(3).zero?
    end
    Island.new(award:, ledger:, devices:, grid_events:)
  end

  def random_home(device, random)
    owed = random.rand(1..2_000_000)
    case random.rand(10)
    when 0 then home(device, :absent, 0, owed: 0)
    when 1 then home(device, :disputed, 0, owed:, evidence: random.rand(0..4_000_000), metered: random.rand(0..2_000_000))
    when 2, 3 then home(device, :short, random.rand(0...owed), owed:)
    else home(device, :delivered, owed, owed:)
    end
  end
end

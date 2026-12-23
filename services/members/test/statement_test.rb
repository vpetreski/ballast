# frozen_string_literal: true

require_relative "support"

class StatementTest < Minitest::Test
  def setup
    @award = Story.award
    @ledger = Ledger.new(@award)
    @ledger.settle("event-1", Story.homes, at_us: 86_000_000)
  end

  # The worked example of services/ledger/README.md, home by home.
  def test_the_ledgers_worked_example
    assert_equal [192_000 - 19_200 + 5_000 - 500, 0], totals("home-1")
    assert_equal [192_000 - 19_200 + 2_000 - 4_500 - 200, 0], totals("home-2")
    assert_equal [0, 0], totals("home-3")
    assert_equal [0, 192_000 + 3_500], totals("home-4")
  end

  def test_each_amount_comes_with_its_calculation
    assert_equal(
      { availability: "16 kW ÷ 4 homes × 4 h × 0.012 ISL per kW and hour",
        utilisation: "40,000 J ÷ 3,600,000 J per kWh × 0.18 ISL per kWh",
        penalty: "60,000 J ÷ 3,600,000 J per kWh × 0.18 ISL per kWh × 150 %" },
      calculations("home-2").except(:fee)
    )
    assert_equal({ availability: "16 kW ÷ 4 homes × 4 h × 0.012 ISL per kW and hour", penalty: "0.192000 ISL" },
                 calculations("home-3"))
  end

  def test_standing_ready_is_explained_by_the_least_power_that_was_armed
    @ledger.settle("event-1", Story.homes, at_us: 86_000_000, armed_w: 12_000)
    @ledger.settle("event-2", Story.homes, at_us: 90_000_000, armed_w: 8_000)
    ready = statement("home-1").periods.first.ready
    earned = ready.paid.postings.select { it.kind == :availability && it.money.micros.positive? }.sort_by { -it.money.micros }
    told = earned.map { [ready.calculation(it).factors.first.text, it.money.micros, ready.paid.cancelled?(it)] }

    assert_equal [["16 kW", 192_000, true], ["12 kW", 144_000, true], ["8 kW", 96_000, false]], told
    assert_nil Story.statement("home-1", @ledger, [@award], manifests: []).periods.first.ready
                    .calculation(ready.paid.standing.find { it.kind == :availability })
  end

  def test_what_is_set_aside_has_a_limit
    @ledger.settle("event-1", [Story.home("home-4", :disputed, 0, evidence: 900_000, metered: 300_000)], at_us: 86_000_000)
    section = statement("home-4").periods.first.events.first

    assert_equal 5_250, section.held.total.micros
    assert_equal "105,000 J ÷ 3,600,000 J per kWh × 0.18 ISL per kWh", section.calculation(section.held.standing.first).to_s
  end

  def test_a_disputed_home_is_explained_by_its_meter
    section = statement("home-4").periods.first.events.first

    assert_equal "70,000 J ÷ 3,600,000 J per kWh × 0.18 ISL per kWh", section.calculation(section.held.postings.first).to_s
  end

  def test_a_correction_shows_both_entries_and_the_new_amount
    @ledger.settle("event-1", Story.homes[0..2] + [Story.home("home-4", :delivered, 70_000)], at_us: 200_000_000)
    statement = statement("home-4")
    event = statement.periods.first.events.first

    assert_equal [0, 192_000 - 19_200 + 3_500 - 350], [statement.held.total.micros, statement.total.micros]
    assert_equal([[3_500, -3_500]], event.held.corrections.map { |pair| pair.map { it.money.micros } })
    assert_predicate statement, :complete?
  end

  def test_nothing_is_explained_with_numbers_that_do_not_fit
    other = Story.award(utilisation_micros_per_mwh: 181_000_000)
    event = Story.statement("home-1", @ledger, [other]).periods.first.events.first

    assert_nil event.calculation(event.paid.postings.find { it.kind == :utilisation })
  end

  def test_it_says_when_something_is_still_on_its_way
    paid = @ledger.postings.select { it.account_id == "member:home-1" }

    assert_predicate statement("home-1"), :complete?
    paid.each do |missing|
      refute_predicate Story.statement("home-1", @ledger, [@award], postings: @ledger.postings - [missing]), :complete?,
                       missing.kind
    end
  end

  def test_a_cancellation_that_overtakes_its_entry_is_not_final
    @ledger.settle("event-1", Story.homes.map { it.with(verdict: :delivered, accepted: 90_000) }, at_us: 200_000_000)
    first = @ledger.postings.find { it.account_id == "member:home-1" && it.kind == :utilisation }

    refute_predicate Story.statement("home-1", @ledger, [@award], postings: @ledger.postings - [first]), :complete?
  end

  # The heart of the matter, on 2,000 random islands: every amount is on the statement once, the sums agree, and every amount
  # that was booked follows from a calculation a person can repeat from what is written.
  def test_every_amount_can_be_checked_by_hand
    2_000.times do |seed|
      island = Story.random(Random.new(seed))
      island.devices.each do |device|
        statement = island.statement(device)

        assert_adds_up(statement, island.ledger, seed)
        statement.periods.flat_map(&:sections).each { |section| assert_explained(section, seed) }

        assert_predicate statement, :complete?, "seed #{seed} #{device}"
      end
    end
  end

  def test_the_order_of_arrival_changes_nothing
    200.times do |seed|
      random = Random.new(seed)
      island = Story.random(random)
      device = island.devices.first

      assert_equal island.statement(device).to_h, island.statement(device, postings: island.ledger.postings.shuffle(random:)).to_h
    end
  end

  private

  def statement(device) = Story.statement(device, @ledger, [@award])
  def totals(device) = statement(device).then { [it.total.micros, it.held.total.micros] }

  def calculations(device)
    statement(device).periods.flat_map(&:sections).flat_map do |section|
      section.paid.postings.map { [it.kind, section.calculation(it).to_s] }
    end.to_h
  end

  def assert_adds_up(statement, ledger, seed)
    { "member" => statement.paid, "held" => statement.held }.each do |name, account|
      booked = ledger.postings.select { it.account_id == "#{name}:#{statement.device_id}" }
      shown = statement.periods.flat_map(&:sections).flat_map { it.public_send(name == "held" ? :held : :paid).postings }

      assert_equal booked.map(&:posting_id).sort, shown.map(&:posting_id).sort, "seed #{seed}"
      assert_equal booked.sum { it.money.micros }, account.total.micros, "seed #{seed}"
      assert_equal account.total, account.sum(account.standing), "seed #{seed}: corrections add up to nothing"
    end
  end

  def assert_explained(section, seed)
    section.postings.reject(&:reversal?).each do |posting|
      calculation = section.calculation(posting)

      refute_nil calculation, "seed #{seed}: no calculation for #{posting}"
      assert_equal calculation.result.micros, (by_hand(calculation.to_s) * 1_000_000).floor, "seed #{seed}: #{calculation}"
      assert_in_delta posting.money.micros.abs, calculation.result.micros, 1, "seed #{seed}: #{calculation}"
    end
  end

  # Reads "200 kW ÷ 50 homes × 10 %" as a person with a calculator would: the numbers and the signs, nothing else.
  def by_hand(text)
    text.split(/ (?=[×÷] )/).reduce(1r) do |result, step|
      number = Rational(step[/[\d.,]+/].delete(","))
      number /= 100 if step.end_with?("%")
      step.start_with?("÷") ? result / number : result * number
    end
  end
end

# frozen_string_literal: true

require_relative "support"
require "members/page"

class PageTest < Minitest::Test
  def setup
    @award = Story.award
    @ledger = Ledger.new(@award)
    @ledger.settle("event-1", Story.homes, at_us: 86_000_000)
  end

  def test_each_home_is_told_what_happened
    { "home-1" => ["Your battery earned 0.177300 ISL", "answered as agreed", "100,000 J"],
      "home-2" => ["Your battery earned 0.170100 ISL", "gave less than agreed", "Missing energy"],
      "home-3" => ["Nothing has been paid out so far", "did not get proof in time", "all of 0.192000 ISL"],
      "home-4" => ["Nothing has been paid out so far", "0.195500 ISL is set aside", "Set aside for", "too far apart"] }
      .each { |device, words| words.each { |text| assert_includes page(device), text, device } }
  end

  def test_power_that_was_sold_and_not_there_is_named
    refute_includes page("home-1"), "Only"
    @ledger.settle("event-1", Story.homes, at_us: 86_000_000, armed_w: 12_000)

    assert_includes page("home-1"), "bought 16 kW of help"
    assert_includes page("home-1"), "Only 12 kW of it stood ready when the grid needed help, and only that is paid."
  end

  def test_the_grid_event_is_told_in_words
    text = page("home-1")

    assert_includes text, "49.622 Hz. It was back after 1 min 21 s."
    assert_includes text, "Day 1, 00:00:00 to 04:00:00"
  end

  def test_an_absent_home_is_not_told_that_it_gave_nothing
    refute_includes page("home-3"), "Your meter"
  end

  def test_an_earning_comes_before_the_fee_that_is_taken_from_it
    assert_match(/Energy\b.*Our fee/m, page("home-1")[/Paid for this event.*?Together/m])
  end

  # A ledger that divides differently: the amount stays, and nothing false is said about it.
  def test_what_does_not_fit_the_rules_is_not_explained
    dearer = @award.with(availability_micros_per_mw_h: @award.availability_micros_per_mw_h + 1_000_000)
    html = Members::Page.of(Story.statement("home-1", @ledger, [dearer], grid_events: [Story.grid_event]))

    assert_includes html, "We cannot show the calculation"
    refute_includes html, "homes stood ready"
    assert_includes html, "Your battery earned 0.177300 ISL"
  end

  # On 300 random islands: whatever column a person adds up, the result is the number printed under it.
  def test_every_printed_column_adds_up
    300.times do |seed|
      island = Story.random(Random.new(seed))
      island.devices.each do |device|
        html = Members::Page.of(island.statement(device))
        html.scan(%r{<table>.*?</table>}m) do |table|
          *column, total = table.scan(%r{<td>(.*?)</td>}).map { |(text)| Rational(text.delete(",").tr("−", "-")) }

          assert_equal total, column.sum, "seed #{seed} #{device}: #{table}"
        end
      end
    end
  end

  def test_debts_and_times
    @ledger.settle("event-1", [Story.home("home-2", :short, 0, owed: 90_000_000)], at_us: 86_000_000)
    @ledger.settle("event-2", [Story.home("home-2", :absent, 0)], at_us: 90_000_000_000)

    assert_includes page("home-2"), "You owe 6.750000 ISL"
    assert_includes page("home-2"), "Day 2, 00:58:39"
    { 11_470_000_000 => "3 h 11 min", 14_400_000_000 => "4 h", 1_000_000 => "1 s", 5 => "less than a second" }
      .each { |us, words| assert_equal words, Members::IslandTime.duration(us) }
  end

  private

  def page(device)
    html = Members::Page.of(Story.statement(device, @ledger, [@award], grid_events: [Story.grid_event]))
    html.gsub(/<[^>]*>/, " ").gsub(/\s+/, " ")
  end
end

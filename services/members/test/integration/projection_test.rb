# frozen_string_literal: true

require "support"
require "integration/stack"
require "members/page"

# The real process against a real Kafka and a real PostgreSQL. What is served must equal, byte for byte, what the pure code
# makes of the records in order.
class ProjectionTest < Minitest::Test
  def setup
    @random = Random.new(Minitest.seed)
    @run = @random.hex(4) # ids of its own, because the topics outlive a test
    @stack = Stack.new
    @stack.reset
  end

  def teardown = @stack.stop

  def test_kills_duplicates_disorder_and_garbage_change_nothing
    islands = islands(24)
    @stack.publish(disorder(islands))
    garbage = Array.new(20) { ("\xFF" * 11).b + @random.bytes(8) }
    @stack.send_raw(garbage, @random)
    kills = kill_until_finished

    assert_operator kills, :>=, 3
    start_and_catch_up

    assert_served islands
    assert_equal ["not a protobuf message of this topic"] * 20, @stack.rejected.values_at(*garbage)
    assert_replay_serves islands
  end

  # Only the holder of the writer's lock writes. When it dies, the other goes on.
  def test_two_processes_do_not_disturb_each_other
    islands = islands(24)
    writers = Array.new(2) { @stack.start(Stack::WRITER) }
    migrate
    @stack.publish(disorder(islands))
    @stack.wait_for("a first batch") { @stack.position.positive? }
    @stack.signal("KILL", writers.sample(random: @random))
    @stack.wait_for("the end of the topics") { @stack.finished? }
    @stack.stop

    start_and_catch_up

    assert_served islands
  end

  def test_it_survives_losing_the_database
    islands = islands(8)
    start_and_catch_up
    messages = disorder(islands)
    messages.each_slice((messages.size / 4) + 1) do |some|
      @stack.publish(some)
      @stack.disconnect
    end
    @stack.wait_for("the end of the topics") { @stack.finished? }

    assert_served islands
  end

  def test_a_booked_amount_is_never_changed_silently
    islands = islands(1)
    posting = islands.first.ledger.postings.first
    forged = posting.with(money: posting.money + Members::Money.new(micros: 1, currency: "ISL"))
    @stack.publish(islands.first.records + [forged])
    start_and_catch_up

    assert_served islands
    assert_equal "this posting_id already says something else", @stack.rejected[Messages.encode(forged)]
  end

  def test_it_finishes_its_batch_and_stops_when_asked
    islands = islands(24)
    @stack.publish(disorder(islands))
    pid = @stack.start
    @stack.wait_for("a first batch") { @stack.position.positive? }
    asked = @stack.now

    assert_predicate @stack.signal("TERM", pid), :success?
    assert_operator @stack.now - asked, :<, 10
    start_and_catch_up

    assert_served islands
  end

  private

  def islands(count) = Array.new(count) { Story.random(@random, prefix: "#{@run}-#{it}-") }

  def migrate
    connection = Members::Database.connect
    Members::Database.migrate(connection)
  ensure
    connection&.close
  end

  # Kills the service each time it has written something, until there is nothing left to write.
  def kill_until_finished
    (0..).each do |kills|
      return kills if @stack.finished?

      before = @stack.position
      pid = @stack.start
      @stack.wait_for("progress") { @stack.position > before }
      @stack.signal("KILL", pid)
    end
  end

  def start_and_catch_up
    @stack.start
    @stack.ready
  end

  # Every message once or twice, in any order across keys. Messages with one key keep theirs, as in Kafka. The last ones
  # come again in their order, as from a sender that crashed.
  def disorder(islands)
    lanes = islands.flat_map(&:records).flat_map { opened_first(it) }.group_by { Messages.key(it) }.values
    turns = lanes.flat_map.with_index { |lane, index| [index] * lane.size }.shuffle(random: @random)
    once = turns.map { lanes[it].shift }
    once.flat_map { [it] * @random.rand(1..2) } + once.last(200)
  end

  def opened_first(record) = record.is_a?(Members::GridEvent) ? [record.with(closed_at_us: nil), record] : [record]

  def assert_served(islands)
    islands.each do |island|
      island.devices.each do |device|
        expected = island.statement(device)
        next assert_equal 404, @stack.get("/v1/statements/#{device}").first if expected.empty?

        assert_equal [200, JSON.generate(expected.to_h)], @stack.get("/v1/statements/#{device}")
        assert_equal [200, Members::Page.of(expected)], @stack.get("/statements/#{device}")
      end
    end
  end

  def assert_replay_serves(islands)
    @stack.stop
    @stack.reset
    start_and_catch_up

    assert_served islands
  end
end

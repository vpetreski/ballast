# frozen_string_literal: true

require_relative "support"
require "messages"
require "members/decoder"

class DecoderTest < Minitest::Test
  Decoder = Members::Decoder

  def test_what_is_written_comes_back
    Story.random(Random.new(7)).records.each { assert_equal(it, Decoder.decode(Messages.topic(it), Messages.encode(it))) }
  end

  def test_what_can_never_be_used_is_refused_with_a_reason
    posting = Messages.message(posting_of("member:home-1"))
    {
      "the message is empty" => nil,
      "not a protobuf message of this topic" => "\xFF\xFF\xFF",
      "the kind is unknown" => changed(posting) { it.kind = 99 },
      "account_id is not one" => changed(posting) { it.account_id = "member:home-1\u0000" },
      "currency is not one" => changed(posting) { it.currency = "" },
      "it has no time" => changed(posting) { it.meta = nil },
      "a reversal must name the entry it cancels, and only a reversal" => changed(posting) { it.reverses_entry_id = "entry-0" }
    }.each do |reason, payload|
      error = assert_raises(Members::Unusable) { Decoder.decode("ledger.postings.v1", payload) }
      assert_equal reason, error.message
    end
  end

  def test_an_unknown_field_is_ignored
    posting = posting_of("member:home-1")
    from_the_future = "\xA2\x06\x03new".b # field 100, a string

    assert_equal posting, Decoder.decode("ledger.postings.v1", Messages.encode(posting) + from_the_future)
  end

  # PostgreSQL never sees what is not a record: whatever the bytes, the answer is a record or a reason.
  def test_no_bytes_do_anything_else
    random = Random.new(3)
    manifest = Members::Manifest.new(message_id: "manifest-1", event_id: "event-1", award_id: "award-1", armed_w: 16_000)
    samples = [Story.award, Story.grid_event, manifest, posting_of("operator")].map { Messages.encode(it) }
    3_000.times do
      bytes = samples.sample(random:).dup
      random.rand(1..4).times { bytes.setbyte(random.rand(bytes.bytesize), random.rand(256)) }
      Decoder::TOPICS.each do |topic|
        assert_kind_of Data, Decoder.decode(topic, bytes)
      rescue Members::Unusable => e
        refute_empty e.message
      end
    end
  end

  private

  def changed(message, &) = message.class.encode(message.dup.tap(&))

  def posting_of(account_id)
    Members::Posting.new(posting_id: "entry-1:#{account_id}", entry_id: "entry-1", account_id:, kind: :utilisation,
                         money: Members::Money.new(micros: 5_000, currency: "ISL"), award_id: "award-1", event_id: "event-1",
                         reverses_entry_id: nil, event_time_us: 86_000_000)
  end
end

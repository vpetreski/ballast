# frozen_string_literal: true

require "members/records"

# A second, independent telling of the ledger's rules (services/ledger/README.md): it pays a small island and publishes the
# postings. The tests check that a statement explains whatever this books. It shares no arithmetic with the code under test.
class Ledger
  Home = Data.define(:device, :verdict, :owed, :evidence, :metered, :accepted)

  attr_reader :postings, :deliveries, :manifests

  def initialize(award)
    @award = award
    @postings = []
    @deliveries = []
    @manifests = []
    @armed = {}
    @verdicts = {}
    @revision = Hash.new(0)
  end

  # A wrong manifest parks the event, so nothing is booked. Then the right one comes again, word for word.
  def confuse(event_id)
    right = @manifests.rfind { it.event_id == event_id }
    @manifests.push(right.with(message_id: "wrong-#{event_id}", armed_w: right.armed_w / 2), right)
  end

  # Books an event. Called again for the same event, it cancels what it booked before and books the correction.
  def settle(event_id, homes, at_us:, armed_w: @award.awarded_w)
    @revision[event_id] += 1
    homes.each { |home| @deliveries << delivery(event_id, home, at_us) }
    @manifests << Members::Manifest.new(message_id: "manifest-#{event_id}-#{@revision[event_id]}", event_id:,
                                        award_id: @award.award_id, armed_w:)
    @armed[event_id] = armed_w
    write(event_id, event_entries(homes), at_us)
    @verdicts[event_id] = homes.to_h { [it.device, it.verdict] }
    write(nil, award_entries, @award.period_end_us)
  end

  private

  def event_entries(homes)
    accounts = homes.to_h { [it, it.verdict == :disputed ? "held:#{it.device}" : "member:#{it.device}"] }
    joules = homes.to_h { [accounts[it], it.verdict == :disputed ? [it.metered, it.owed + (it.owed / 20)].min : it.accepted] }
    price = @award.utilisation_micros_per_mwh
    earned = split(joules.values.sum * price / 3_600_000_000, joules)
    missing = homes.select { it.verdict == :short }.to_h { ["member:#{it.device}", it.owed - it.accepted] }
    [
      [:utilisation, earned], [:penalty, negative(split(missing.values.sum * price * 3 / 7_200_000_000, missing))],
      [:fee, negative(fee(earned))]
    ]
  end

  # How each home came out of all events of the award: the worst counts.
  def standing
    worst = %i[delivered short disputed absent]
    @verdicts.values.reduce { |all, event| all.merge(event) { |_, *verdicts| verdicts.max_by { worst.index(it) } } }
  end

  def award_entries
    verdicts = standing
    paid_w = [@award.awarded_w, *@armed.values].min
    whole = paid_w * (@award.period_end_us - @award.period_start_us) * @award.availability_micros_per_mw_h / 3_600_000_000_000_000
    shares = split(whole, verdicts.to_h { |device, verdict| ["#{verdict == :disputed ? 'held' : 'member'}:#{device}", 1] })
    lost, kept = shares.partition { |account, _| verdicts[account.split(":").last] == :absent }.map(&:to_h)
    [[:availability, shares], [:penalty, negative(lost)], [:fee, negative(fee(kept))]]
  end

  def fee(earned)
    own = earned.select { |account, _| account.start_with?("member:") }
    split(own.values.sum / 10, own)
  end

  # Largest remainder, ties to the smaller id.
  def split(whole, weights)
    return {} if whole.zero? || weights.empty?

    total = weights.values.sum
    parts = weights.sort.to_h { |account, weight| [account, whole * weight / total] }
    order = weights.sort.sort_by.with_index { |(_, weight), index| [-(whole * weight % total), index] }
    order.first(whole - parts.values.sum).to_h.each_key { parts[it] += 1 }
    parts
  end

  def negative(parts) = parts.transform_values(&:-@)

  # Cancels every standing entry of the scope that says something else, then books what is new.
  def write(event_id, entries, at_us)
    wanted = entries.reject { |_, parts| parts.values.all?(&:zero?) }
    mine = postings.select { it.event_id == event_id }.group_by(&:entry_id)
    mine.reject { |id, sides| sides.first.kind == :reversal || mine.key?("#{id}.reversal") }.each do |id, sides|
      parts = sides.reject { it.account_id == "operator" }.to_h { [it.account_id, it.money.micros] }
      next if wanted.delete([sides.first.kind, parts])

      post("#{id}.reversal", :reversal, event_id, negative(parts), at_us, id)
    end
    wanted.each { |kind, parts| post("#{event_id || @award.award_id}.#{kind}.#{postings.size}", kind, event_id, parts, at_us) }
  end

  def post(entry_id, kind, event_id, parts, at_us, reverses = nil)
    parts = parts.reject { |_, micros| micros.zero? }
    parts.merge("operator" => -parts.values.sum).each do |account_id, micros|
      money = Members::Money.new(micros:, currency: @award.currency)
      postings << Members::Posting.new(posting_id: "#{entry_id}:#{account_id}", entry_id:, account_id:, kind:, money:,
                                       award_id: @award.award_id, event_id:, reverses_entry_id: reverses, event_time_us: at_us)
    end
  end

  def delivery(event_id, home, at_us)
    Members::Delivery.new(
      message_id: "verified-#{event_id}-#{home.device}-#{@revision[event_id]}", event_id:, award_id: @award.award_id,
      device_id: home.device, from_us: at_us - 81_000_000, to_us: at_us, owed_j: home.owed, evidence_j: home.evidence,
      metered_j: home.metered, accepted_j: home.accepted, verdict: home.verdict
    )
  end
end

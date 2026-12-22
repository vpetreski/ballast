import { useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { send } from "./api.ts";
import type { Proposal } from "./shapes.ts";

const hz = (uhz: number) => `${(uhz / 1e6).toLocaleString("en-US", { maximumFractionDigits: 3 })} Hz`;

/** What the copilot says about an event, and the place where a person decides. */
export function Explanation({ proposal }: { proposal: Proposal }) {
  const { findings, change, rationale, decision } = proposal;
  return (
    <>
      {findings.map((finding) => (
        <blockquote key={finding.text}>
          {finding.text}
          {finding.citations.map(({ query_id, result_sha256 }) => (
            <cite key={query_id} title={result_sha256}>
              Source: {query_id}, result {result_sha256.slice(0, 12)}
            </cite>
          ))}
        </blockquote>
      ))}
      {change && (
        <p>
          It proposes for the next order: react from {hz(change.deadband_uhz)} below 50 Hz, with full power at{" "}
          {hz(change.full_at_uhz)} below. {rationale?.text}
        </p>
      )}
      {decision ? (
        <p>
          <b>{decision.outcome === "APPROVED" ? "Approved" : "Rejected"}</b>
          {decision.operator_id ? ` by ${decision.operator_id}` : ""}.
        </p>
      ) : (
        change && <Decide proposalId={proposal.proposal_id} />
      )}
    </>
  );
}

function Decide({ proposalId }: { proposalId: string }) {
  const id = useId();
  const client = useQueryClient();
  const [reason, setReason] = useState("");
  const [said, setSaid] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const decide = async (outcome: "APPROVED" | "REJECTED") => {
    setSending(true);
    const path = `proposals/${encodeURIComponent(proposalId)}/decision`;
    const problem = await send("copilot", path, { outcome, reason });
    setSaid(problem ?? (outcome === "APPROVED" ? "Approved." : "Rejected."));
    setSending(false);
    await client.invalidateQueries({ queryKey: ["copilot"] });
  };
  return (
    <div className="decide">
      <label htmlFor={id}>Reason</label>
      <input
        id={id}
        type="text"
        value={reason}
        maxLength={500}
        onChange={(event) => setReason(event.currentTarget.value)}
      />
      <button type="button" disabled={sending} onClick={() => void decide("APPROVED")}>
        Approve
      </button>
      <button type="button" disabled={sending} onClick={() => void decide("REJECTED")}>
        Reject
      </button>
      <p role="status">{said}</p>
    </div>
  );
}

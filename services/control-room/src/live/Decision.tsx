import { useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useState } from "react";
import { SIGN_IN_FIRST, send } from "./api.ts";
import type { Proposal } from "./shapes.ts";

const hz = (uhz: number) => `${(uhz / 1e6).toLocaleString("en-US", { maximumFractionDigits: 3 })} Hz`;

/** A citation is a question that anybody can ask again: pulse knows the telemetry, the copilot the rest. */
const whereToAsk = (query: string) =>
  `/api/${query.startsWith("/v1/telemetry/") ? "pulse" : "copilot"}${query}`;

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
              Source: <a href={whereToAsk(query_id)}>{query_id}</a>, result {result_sha256.slice(0, 12)}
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
  const [stranger, setStranger] = useState(false);
  const decide = async (outcome: "APPROVED" | "REJECTED") => {
    setSending(true);
    const path = `proposals/${encodeURIComponent(proposalId)}/decision`;
    const problem = await send("copilot", path, { outcome, reason });
    setStranger(problem === SIGN_IN_FIRST);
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
      {stranger && (
        <SignIn
          onSignedIn={() => {
            setStranger(false);
            setSaid("You are signed in. Now decide.");
          }}
        />
      )}
    </div>
  );
}

/** The copilot answers with a cookie that this page cannot read, so nothing is kept here. */
function SignIn({ onSignedIn }: { onSignedIn: () => void }) {
  const id = useId();
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const enter = async (event: FormEvent) => {
    event.preventDefault();
    const refused = await send("copilot", "session", { password });
    if (refused === null) onSignedIn();
    else setProblem(refused === SIGN_IN_FIRST ? "That is not the password." : refused);
  };
  return (
    <form className="decide" onSubmit={(event) => void enter(event)}>
      <label htmlFor={id}>
        Operator's password (<code>COPILOT_OPERATOR_PASSWORD</code> in <code>.env</code>)
      </label>
      <input
        id={id}
        type="password"
        autoComplete="current-password"
        required
        maxLength={200}
        value={password}
        onChange={(event) => setPassword(event.currentTarget.value)}
      />
      <button type="submit">Sign in</button>
      <p role="alert">{problem}</p>
    </form>
  );
}

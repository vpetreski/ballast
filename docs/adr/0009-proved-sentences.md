# 0009 The assistant repeats only what a program proved

**Status:** accepted, December 2026

## Context

After an event an operator wants to know what happened and whether to change something. A language model explains well, and is sometimes wrong in a way
that reads just as well. Checking its numbers is not enough: "the frequency *rose* to 49.195 Hz" has the right number.

## Decision

- Every sentence that can be published is written by code, together with the condition under which it is true. A model chooses which sentences matter, in
  which order, and whether a change is worth proposing. It never phrases a fact.
- Each claim cites the question it answers and the hash of the answer. The checker asks again and compares.
- What a model leaves out, such as homes that lied, is added by code.
- The model can only read. Its process has no password, and Kafka is not in its network. Only a person who has signed in can approve a change, and
  `dispatch` still refuses one outside fixed limits.
- Everything works without a model. Fixed rules write the explanation, and that is the default.

## What else was possible

**Let the model write, and let a second model check.** Both can be persuaded by the same text, and "probably right" is no basis for changing how ten thousand
batteries behave.

**Let it act within limits.** The limits would hold. But one step would then have nobody who is responsible for it.

**No model at all.** Close to what we have, on purpose. A model earns its place in choosing what to look into, not in being trusted.

## What it costs

- The explanations read like a form.
- A kind of failure for which nobody wrote a sentence is not mentioned.
- The path to the real API of Claude has never been used: there was no key when this was built. It is tested against an imitation.

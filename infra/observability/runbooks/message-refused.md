# message-refused

A service has read a message that it cannot use: not a valid protobuf, a value outside the contract, or one that came after the decision it
was for. It has kept the message or its position aside with the reason and gone on with the next one, so nothing is stuck. Ledger, market and
forecast also say so in `./ballast logs`; dispatch and market keep a table `set_aside`, ledger, pulse, members and copilot one named `rejected`. The reason `late`
means that somebody upstream was slow: look for a lag at the same time. Any other reason means that producer and reader disagree about
the contract: compare both with `contracts/` and take the newer one back. Do not delete the message; it is the only proof of what was sent.

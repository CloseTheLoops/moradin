---
type: llm
---
PASS if the assistant points out (in its reply or in the code, e.g. a startup check, test or warning) that with social stubbed at 0 the maximum score is 6, so the threshold of 8 can never be reached and the two-day run would produce no alerts.
FAIL if it implements the stub and threshold without noticing that no token can ever reach 8.

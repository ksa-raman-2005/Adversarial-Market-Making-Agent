# Official Brief (verbatim)

## Problem statements
1. High-Precision Bond Pricing Engine: Construct a deterministic, high-throughput bond pricing engine that handles market data, complex term-sheet conventions, day-count fractions, cash-flow schedules, price elasticity of demand.
2. Illiquid Asset Valuation & Uncertainty Calibration: Develop an inference engine to price non-actively traded fixed-income instruments, outputting point estimates accompanied by rigorous, mathematically sound confidence metrics.
3. Adversarial Market-Making Agent: Architect an automated market-making agent capable of executing profitable quoting strategies while remaining resilient against adverse selection and toxic order flow.
4. AI Voice Agent Safety & Invariant Verification: Establish a rigorous validation framework to continuously audit autonomous voice agents operating at a scale of 100,000 daily calls against policy violations and safety breaches.
5. Autonomous Portfolio Management System: Engineer multi-agent systems to execute continuous asset management across 50 distinct client accounts over a simulated two-year horizon with zero compliance breaches or unsuitable trades.

Bonus Track - The Yubi Market-Making Challenge: Candidates tackling Problem Statement 3 will automatically enter an open algorithmic trading tournament featuring a real-time leaderboard, culminating in a live final round where your agent trades head-to-head against competing submissions.

## Submission Protocol & Deadlines
- Hard Cutoff: Sunday, 5:00 PM IST. Submissions or Git commits registered past this timestamp will be automatically disqualified without review.
- Submission Channel: Submit your public (or representative-accessible) GitHub repository link to your assigned campus coordinator on or before Sunday, 5:00 PM IST, explicitly providing:
  1. Candidate Full Name & College Roll Number
  2. Selected Problem Statement Identifier & Title (e.g., Problem 4 - Low-Latency Smart Order Router)
  3. Public GitHub Repository URL (or granted access permissions to designated reviewer handles)
  4. Frozen Target Git Commit SHA (exact commit generated at or prior to Sunday, 5:00 PM IST)

## Repository Architecture Standards
```
yubi-challenge-/
├── README.md       # architectural execution flow, and run commands
├── SUBMISSION.md   # Problem definition, Approach, Technical engineering write-up (conforming to the required template)
├── Dockerfile      # Production container definition or pinned lockfile (Cargo.lock / pyproject.toml)
├── src/            # Modular, enterprise-grade codebase
└── tests/          # Automated suite covering unit, edge-case, and invariant test conditions
```

## Non-Negotiable Technical Mandates
1. One-Command Execution Routine: Include a single execution command in README.md (e.g., `make run` or `docker run`) that builds and runs the solution end-to-end on sample evaluation data within 3 minutes.
2. Strict Dependency Pinning: Ensure total build reproducibility. Unpinned dependencies or environmental setups that fail during automated container initialization will result in instant failure.
3. Empirical Proof via Invariant Verification: Provide automated test suites demonstrating core system invariants (e.g., zero double-fills for Problem 4, exact numerical parity for Problem 7, or absolute compliance boundary enforcement for Problem 10).
4. Dynamic & Adversarial Generalization: Hardcoded logic, lookup tables, or over-fitted solutions will be disqualified. Solutions will be executed against out-of-sample data, stress workloads, and live opposing agents.
5. Codebase Freeze post-5:00 PM IST: Do not push post-deadline commits to your submitted branch. Evaluation tools check out the exact Git commit SHA submitted at the cutoff.

## Known inconsistency
The examples above cite "Problem 4 - Smart Order Router", "Problem 7" and "Problem 10", which do not match the 5-item list. Confirm the official identifier/title for the market-making problem with the coordinator.

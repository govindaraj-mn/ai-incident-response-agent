# Architecture diagram (mermaid)

```mermaid
flowchart TD
    A[Alert / POST /incidents] --> B[intake: load simulator]
    B --> C[classify: LLM]
    C --> D[collect: MCP diagnostic tools]
    D --> E[RAG: runbooks TF-IDF]
    E --> F[hypothesize]
    F --> G{evaluate sufficient?}
    G -- no, loops<max --> D
    G -- yes --> H[diagnose: root cause]
    H -- low confidence --> R[report + escalate]
    H --> P[plan remediation]
    P -- no safe action --> R
    P --> AP[approval gate]
    AP -- pending --> W[awaiting_approval: pause]
    W -- POST /approve --> X[execute: approved only]
    X --> V[verify: re-check health]
    V -- healthy --> R[report: resolved]
    V -- still bad --> R[report: escalated]
    D <--> M[(Simulator state)]
    X <--> M
    V <--> M
    E <--> RB[(Runbooks)]
    C <--> L[LLM: Google or deterministic]
```

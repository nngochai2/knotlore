# Which sources should Knotlore support next?

Research date: 2026-12-28. Status: input for a decision, not a decision.

## Answer

Today's sources reflect one team's setup. For the audience in [ADR-0027](../adr/0027-product-positioning-knotlore.md), the evidence points to this order:

| Order | Source | Why | Confidence |
|---|---|---|---|
| 1 | **Git history** ([#30](https://github.com/nngochai2/knotlore/issues/30)) | About 91% of developers use Git, about 5% TFVC. Without it, most teams can't get an answer to Knotlore's headline question. | High |
| 2 | **Jira** | The most used dedicated tracker found (46% in 2025). Git commits usually cite an issue, so it joins commits to specs. | Medium-high |
| 3 | **Confluence** | The most used knowledge tool: 55% of those who use one at work. The next tools are at 41% and 32%. | High on demand |
| Alongside | **Plain Markdown folders** | A small extension of the Obsidian adapter. Covers specs and ADRs kept in a repo. | Low on demand, high on cost |

Confluence has the strongest demand figure of the three. It is third because of dependencies: specs only connect to files through issues and commits. That ordering is a judgement, not a survey result.

## Does the need exist?

Yes. This is the best-supported finding. From the Stack Overflow 2026 survey:

- **85.2%** say project goals or requirements are context their AI agents most need, ahead of code and technical docs (73.3%), related tickets (36.9%) and commits, pull requests or release notes (26.3%) (n = 12,678) [1].
- Among people who find work context hard to get, 63.2% cite incomplete information, 60.9% knowledge kept in people's heads, 56.5% outdated information and 53.4% information spread over too many tools [2].
- **93%** say source attribution matters for trusting AI output [2]. Knotlore already records provenance on every link.

## What people use

### Where knowledge lives

Stack Overflow 2026, people who used a knowledge management platform for work (n = 9,142) [3]:

| Tool | Share | Knotlore today |
|---|---|---|
| Confluence | 55.2% | No |
| Google Workspace / Drive / Docs | 41.1% | Only as exported `.docx` |
| SharePoint | 32.0% | Only as synced or downloaded `.docx` |
| Notion | 18.6% | No |
| Obsidian | 2.8% | Yes |
| Azure DevOps (as a wiki) | 0.8% | No (work items only) |

About 62% of respondents use such a platform at all, so Confluence is roughly a third of *all* respondents. Obsidian is mostly a personal tool; it is a good demo source but a weak basis for reaching teams.

### Where code and work items live

- **Version control:** Git 90.7%, Azure DevOps Server (TFVC) 4.6% in 2026 [4].
- **Code hosting at work:** GitHub 56.0%, GitLab 31.3%, Bitbucket 11.4%, Azure DevOps 11.4% (n = 4,519) [4]. A second table in the same article gives Bitbucket 9.1% and Azure DevOps Server 10.0%.
- **Collaboration tools, 2025:** GitHub 81%, Jira 46%, GitLab 36% [5]. The GitHub figure covers the product as a whole, not GitHub Issues.

### Supporting signals

- Atlassian reports over 1 million monthly active users of its MCP server and Teamwork Graph CLI combined, more than doubling in a quarter [6].
- The community server `mcp-atlassian` (Jira and Confluence) has about 6,200 GitHub stars [7].
- Users of comparable open-source tools asked for these connectors: AnythingLLM ([Confluence](https://github.com/Mintplex-Labs/anything-llm/issues/1180), [Jira](https://github.com/Mintplex-Labs/anything-llm/issues/4014)) and [RAGFlow](https://github.com/infiniflow/ragflow/issues/12313).

## What the code does today

Checked on 2026-12-28 at `22db22f`.

1. **Teams on Git get no commit or file links.** The Azure DevOps adapter follows only `vstfs:///VersionControl/Changeset/…` links. File links come from TFVC changesets or attached diffs; linked Git commits and pull requests are ignored, even for Azure DevOps teams that use Git.
2. **A plain Markdown folder mostly loses its links.** In a dry run, `[[a]]` became a relationship and `[b](b.md)` did not. Hidden folders such as `.kiro/specs` are skipped. Each note becomes one entity, so requirement IDs inside it aren't extracted.
3. **`.docx` files from SharePoint or Google Drive work** once they are in a local folder. Those two need documentation before they need a connector.

## The candidates

**Git history.** Works from a local clone, needs no credentials and doesn't depend on the host. The schema already has `COMMIT`, `CHANGES` and `REFERENCES`. The limit is link quality: in one study of six open-source projects about 60% of commits were linked to an issue [8]. Show coverage ("61% of commits cite an issue") instead of implying completeness.

**Jira.** [ADR-0030](../adr/0030-traceability-sources-git-history-and-issue-tracker.md) planned Jira Data Center only. That needs revisiting: Atlassian stopped selling Data Center to new customers on 2026-03-30 and ends it on 2029-03-28 [9]. Which edition to support first is open: Data Center is shrinking, but teams entirely on Atlassian Cloud already have Atlassian's own graph (see [Competition](#competition)). Settle it in the interviews below. [#54](https://github.com/nngochai2/knotlore/issues/54) is a live-actions plugin, a different thing from this adapter.

**Confluence.** Pages come through a REST API with a structured body, and can be searched by last-modified date [10], which suits incremental runs. Requirement tables in pages resemble the ones the docx rules already read, so much of the rule engine may carry over. That needs a prototype. Share the client and sign-in with Jira.

**Plain Markdown.** Resolve `[text](file.md)` links, allow chosen hidden folders, and extract requirement IDs. Tools such as Kiro and Spec Kit keep specs as Markdown in the repo, but I found no reliable adoption figure for them.

### Later, or not yet

| Source | Position |
|---|---|
| GitHub / GitLab issues | Next tracker after Jira. Large user base, but the figures don't show how many keep *requirements* there. |
| SharePoint, Google Drive connectors | Document the synced-folder route first. A direct connector adds tenant sign-in and permissions work. |
| Notion | 18.6%. Wait for requests. |
| Excel, PDF | No usable demand figures found. Ask users. |
| DOORS, Jama, Polarion | Used in regulated work. Wait for a real user, then look at a standard exchange format before any vendor API. |
| Slack, Teams | 45.4% use internal chat for work answers [2], but it is unstructured and sensitive, and a poor fit for rule-based extraction. |
| More Obsidian or TFVC work | Maintain; don't expand for reach. |

## Competition

The problem is contested. "Give the agent our company context" already has well-funded products:

- **Atlassian Teamwork Graph** combines Jira, Confluence and code from several repositories with third-party connectors, and serves coding agents such as Claude Code and Cursor through a CLI and MCP servers [11]. The CLI is free during its beta; most enriched queries use paid Rovo credits [12]. Its admin pages also list connecting Confluence Data Center to the (cloud) graph.
- **Unblocked** offers a context layer over GitHub, Slack, Jira and Confluence through MCP [13].

General open-source graph and memory tools are popular: Cognee and Graphiti have about 33,000 GitHub stars each, by third-party counts from December 2026 [14].

So a Jira or Confluence connector alone isn't a reason to choose Knotlore, least of all for a team entirely on Atlassian Cloud. What remains distinct is the combination: self-hosted, no LLM in the core path, requirement-level IDs taken from Word and Markdown specs, mixed or on-premises tools, and the source shown for every link.

Searches found no established open-source project covering the whole chain from spec to issue to commit to file. The nearest were [TraceVault](https://github.com/dsafetyexit/tracevault) (Atlassian-based, regulated audits) and [reqtrace-mcp](https://github.com/todd530/reqtrace-mcp) (a portfolio project). This was not an exhaustive search.

## How far to trust this

- **Usage is not demand for Knotlore.** These surveys show what people use, not what they would connect.
- **The samples aren't the target audience.** They cover developers in general; teams with long-lived, document-heavy systems may use more Word, SharePoint and on-premises tools. No recent survey found measures where those teams keep requirements.
- **Survey pages were read through search extracts,** because this environment blocks the survey sites. Check a figure at its source before quoting it publicly.
- **Jira's 46% is from 2025.** No 2026 tracker figures were found.

### Cheapest way to check

1. Pin a GitHub issue asking "Which source do you need?", with one comment per source to vote on.
2. Ask 5 to 8 people who maintain long-lived systems: where is a requirement written down, how does a commit refer to it, and would you be allowed to run this?
3. Change the order if most of them say SharePoint/Word or GitHub Issues.

## Sources

1. [Stack Overflow 2026: Knowledge data](https://survey.stackoverflow.co/2026/knowledge/data)
2. [Stack Overflow 2026: Knowledge](https://survey.stackoverflow.co/2026/knowledge) and [sources for work-related answers](https://survey.stackoverflow.co/2026/knowledge/data/knowledge-q)
3. [Stack Overflow 2026: Knowledge management tools](https://survey.stackoverflow.co/2026/technology/data/know-mgmt)
4. [JetBrains: Top version control tools, November 2026](https://blog.jetbrains.com/teamcity/2026/11/top-version-control-tools/)
5. [Stack Overflow 2025 press release](https://stackoverflow.co/company/press/archive/stack-overflow-2025-developer-survey/)
6. [Atlassian Q4 FY26 shareholder letter](https://www.atlassian.com/blog/company-news/shareholder-letter-q4fy26)
7. [sooperset/mcp-atlassian](https://github.com/sooperset/mcp-atlassian)
8. [Traceability in the Wild (2018)](https://arxiv.org/html/1804.02433.pdf)
9. [Atlassian: Data Center end of life](https://www.atlassian.com/licensing/data-center-end-of-life)
10. [Confluence: searching with CQL](https://developer.atlassian.com/cloud/confluence/advanced-searching-using-cql/) and [expansions](https://developer.atlassian.com/server/confluence/expansions-in-the-rest-api/)
11. [Atlassian: Code Context announcement, August 2026](https://www.businesswire.com/news/home/20260812249676/en/Atlassian-Announces-Code-Context-Bringing-Codebase-Understanding-Into-the-Teamwork-Graph) and [The New Stack on opening the graph to agents](https://thenewstack.io/atlassian-teamwork-graph-agents/)
12. [Teamwork Graph CLI FAQ](https://developer.atlassian.com/cloud/twg-cli/faq/)
13. [Unblocked](https://getunblocked.com/unblocked-mcp/)
14. [Cognee alternatives 2026 (third-party comparison)](https://xerj.org/compare/cognee-alternatives-2026)

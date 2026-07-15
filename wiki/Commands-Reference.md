# Commands Reference

All slash commands supported by Bunty. Send these in any topic thread in the Telegram group.

## Job Search

| Command | What it does |
|---------|-------------|
| `/autoapply` | Find new Easy Apply jobs + apply automatically (no approval step). Results post to Jobs topic. |
| `/findjobs` | Search LinkedIn Easy Apply jobs. Each result sent with ✅ Apply / ❌ Skip buttons. |
| `/applyjobs` | Apply to all jobs you've approved via ✅ (manual approval flow). Claude tailors your resume per job. |
| `/mystatus` | Full job application pipeline grouped by stage. |
| `/update <id> <stage> [note]` | Update an application stage. |

**Application stages:** `applied` → `phone_screen` → `interview` → `offer` → `rejected`

**Update example:**
```
/update 12 phone_screen Got a call from recruiter
/update 12 interview Onsite scheduled for Friday
```

## Networking

| Command | What it does |
|---------|-------------|
| `/feed` | Scans your LinkedIn feed. Sends posts with approve buttons for commenting or connecting. |

## Daily Tools

| Command | What it does |
|---------|-------------|
| `/schedule` | Posts today's Google Calendar summary to the Daily topic. |
| `/emails` | Fetches last 2 hours of Gmail, summarized by Claude. |
| `/jobs` | Parses LinkedIn job alert emails from Gmail. |
| `/stocks` | Triggers a stock drop check for your watchlist. Results post to Stocks topic. |

## Content

| Command | What it does |
|---------|-------------|
| `/post <topic>` | Generates and publishes a LinkedIn post on the given topic. |
| `/digest` | Fetches today's tech news digest (AWS, .NET, Kafka, fintech) to the Daily topic. |

**Post example:**
```
/post lessons learned migrating from on-prem to EKS
```

## Utility

| Command | What it does |
|---------|-------------|
| `/start` | Welcome message with quick command list. |
| `/help` | Full command reference inside Telegram. |

## Natural Language (via Claude)

You can also just chat with Bunty in the Chat topic. Claude understands natural language for:

- **Calendar**: "Schedule a meeting with john@company.com tomorrow at 2pm called 'Sync up'"
- **Calendar**: "What do I have next week?" / "Delete my 3pm meeting tomorrow"
- **Stocks**: "Add NVDA to my watchlist" / "What's in my watchlist?" / "Remove TSLA"
- **Jobs**: "How many interviews do I have?" / "Check my job pipeline"
- **Email**: "Summarize my emails from today"
- **General**: Career advice, coding help, AWS/DevOps questions, anything

Claude keeps the last 20 messages in context so follow-up questions work naturally.

## Inline Buttons (Job Flow)

When `/findjobs` runs, each job is sent with two buttons:

- **✅ Apply** — marks job as approved; `/applyjobs` will auto-apply using a tailored resume
- **❌ Skip** — dismisses the job

When `/autoapply` runs, it skips the approval step and applies immediately.

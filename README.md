# Pulse loop

Run an employee pulse survey by chatting with Claude. Start from a Workday export, send it through whatever chat tool you use, and get back themes you can act on. No code, no server and no new survey product.

![Survey results for a made-up company](docs/results.png)

Everything here uses a made-up company. No real employer's data or code was used.

> **Status.** The commands behind phase 1 are tested on a messy made-up export. Two sample runs have been completed in Claude, the second with the question library. The latest changes have not been run there yet. It has not yet been run with a real form or a real Slack or Teams workspace. Try the sample first, then a small real group.

## For HR: install it and run it

You need a paid Claude plan with Cowork, your company's approval to use employee data in Claude, and Microsoft Forms or Google Forms.

1. In Claude, open **Customize**, then **Plugins**, then **Add**, then **Add marketplace**, and enter `Falconanalytics-ai/pulse-loop`. Install **pulse-survey**. Or download [pulse-survey-plugin.zip](pulse-survey-plugin.zip) and choose **Upload plugin**.
2. Start a Cowork task and type: **Show me a pulse survey with the sample company.**
3. When you're ready for a real one, attach your employee export and type: **Help me run a pulse survey.**

| Step | What Claude does | What you do |
|---|---|---|
| 1. Employee list | Finds the right columns, leaves out leavers, people on leave and repeats, merges small departments | Attach the export. Only names, department and status are needed |
| 2. Questions | Shows eight categories, such as Engagement and Collaboration, with three questions each. Checks the wording and the group sizes | Pick questions, change the wording, choose which departments get each one, and approve |
| 3. Send | Writes the form text and the chat message. Posts it in Slack or Teams if you have connected them | Make the form, approve the message and where it goes |
| 4. Replies | Removes names, sets serious comments aside for you, finds themes, hides small groups | Download the replies from the form and attach them |
| 5. Act | Builds the results page, marked as a draft until you approve it, suggests one change, and drafts the "what we heard" note | Approve both, and pick one change |

**Why a form, and not replies in chat?** A reply to a Slack or Teams message shows who wrote it. A form can hide that, works with any chat tool, and is probably already approved by your IT team.

![Choosing questions and departments](docs/picker.png)

**Nothing goes out without two approvals:** first the exact questions and who gets them, then the message. The script won't write the form until the questions are approved, and changing even one word means approving again. The message is held back by Claude's instructions, not by code, so read it before you say yes.

**Different questions for different departments** still use one form and one link. Keep at least one question for everyone, or you can't compare departments. The questions in the library were written for this project and aren't a tested survey scale.

### What stays private

- The form doesn't record names, as long as that setting is off. If names turn up in the replies, the tool stops and tells you.
- Claude is told to work from counts, not to read your employee list. Pay, birth dates and other extra columns are ignored, but it's better to leave them out of the export.
- Names on your employee list are removed from comments before Claude reads them. Nicknames can slip through.
- Nothing is shown for fewer than 5 people. If a hidden group could be worked out from the total, the next smallest is hidden too.
- **Whoever owns the form can still read comments as written, without names.** The form tells employees that.
- Your files and the conversation are kept with your Claude account until you delete them. Anthropic's [Cowork page](https://support.claude.com/en/articles/13345190) and [audit page](https://support.claude.com/en/articles/13455879-claude-for-work-audit-logs-and-compliance-api) explain what an admin can see, so share them with your privacy team.

## The three phases

| Phase | For | What it adds | Built with | State |
|---|---|---|---|---|
| **1. Ask and listen** | HR, no technical help | A survey run from a chat with Claude | Claude plugin, a form | Ready to try |
| **2. Run by itself** | A company that surveys every month | A Slack bot: answers inside Slack, no form to export, nobody asked twice | LangGraph, Claude API | Works on made-up data. Not yet run with live Claude or Slack |
| **3. Did it work?** | Teams that act on the results | Tests whether a change helped, or everyone just had a better month | Causal inference | Works on made-up data |

Evals run through all three. They test the rules with mistakes made on purpose.

## What we used, and whether it earned its place

| Tool | Verdict |
|---|---|
| **Claude Cowork plugin** | Right for phase 1. HR gets a conversation, and the counting and privacy rules are ordinary code that gives the same answer each time |
| **LangGraph** | Not needed in phase 1, because the conversation keeps track. Worth it in phase 2, where a program waits days for replies and must survive a restart |
| **Evals** | The most useful of all. They showed where the rules fail |
| **Causal inference** | Worth it in phase 3, but only if you plan the rollout first |
| **RAG** | A small job in phase 2: follow-up questions. We don't use it to find themes |

## What we learned building it

These come from testing phases 2 and 3 on the made-up company. Run `python -m evals.run` to get these numbers yourself. It takes about 20 seconds and needs no key. We wrote both the rules and the examples, and made some examples hard on purpose, so treat the scores as a list of weak spots, not as accuracy in real use.

**1. LangGraph saves everything, including what employees wrote.** It stores every step so it can resume. If comments pass through its state, they stay in that file too, even after you delete the replies. So comments never enter the state, and a test searches the saved file to prove it.

**2. Simple rules miss the comments that matter most.** Our word list caught 6 of 8 serious comments. It missed "He always finds a reason to put his hand on my back." So every employee sees where to get help, whatever they write.

**3. Search would have hidden a problem.** Asked "Are people burning out?", keyword search found none of the 9 comments about workload, because none used those words. Across nine questions, it found 30% of what a perfect top 10 would. All 65 comments fit in one AI request, so the themes step reads every one. Search that matches meaning should do better, but we haven't tested it.

**4. A before-and-after chart gave the change too much credit.** In our company the true effect is +0.35 points, because we set it. Before and after says +0.68. Comparing with teams still waiting says +0.46, with a likely range of +0.34 to +0.58. Over 300 made-up companies that method averages +0.35.

**5. Starting with last month's lowest-scoring teams spoils the test.** It feels fair, but a bad month usually improves by itself. The better method then averages +0.47 instead of +0.35, and its range holds the truth only 60% of the time. Pick the order at random, before you announce anything.

**6. Our checks can't tell if a theme is true.** They catch made-up amounts, copied quotes, names and themes with too few people: 6 of 7 kinds of planted mistake. They miss a theme that points to comments about something else. That needs a person, or a second AI that has itself been tested.

**7. Make the AI account for every comment.** In two runs on the same sample, one counted 5 comments about workload and the other counted 9. Now each comment has to go in a theme or on a "not in a theme" list, and the report refuses if one is missing.

**8. Show the doubt instead of hiding it.** A third run counted 7. Five comments clearly say there is too much work, and four more could be read either way, such as "Skipping lunch is normal here now." So Claude must write down what counts before it counts, and list the unclear comments for HR to settle. Until then the page shows "5 to 9". We haven't yet measured how much this steadies the counts from run to run.

## Phases 2 and 3, for developers

You need Python 3.12 or newer. No AI key and no Slack are needed to look around, because a scripted stand-in plays the AI.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pulse tour               # the whole loop in a few seconds
```

`python -m pulse` lists the single steps. You can close the terminal between them, because it remembers where it was. `docs/index.html` shows the same run as a web page.

```mermaid
graph LR
  A[Draft questions] --> B{Check}
  B -- problems --> A
  B --> C([HR approves])
  C -- change it --> A
  C --> D[Send in Slack]
  D --> E([Wait for replies])
  E --> F[Find themes]
  F --> G{Check}
  G -- problems --> F
  G --> H([HR approves])
  H --> I[Share results]
  I --> J[Try a change in waves]
  J --> K[Did it work?]
```

Rounded steps wait for a person. After three failed checks, a person takes over. The last two steps are separate from the LangGraph workflow, because they happen over months.

Read the code in this order. Each file starts with what it does and why.

| File | What it does |
|---|---|
| `pulse/graph.py` | The workflow, step by step |
| `pulse/checks.py` | The rules for questions, comments and themes. No AI |
| `pulse/store.py` | Where replies are kept, and what is deliberately not kept |
| `pulse/ai.py` | The only file that talks to Claude |
| `pulse/effect.py` | Did the change work? |
| `pulse/search.py` | Finds comments that match a question |
| `pulse/slack_app.py` | Sends the survey and receives replies |
| `plugin/` | Phase 1. `SKILL.md` holds the conversation, and `scripts/` the counting and privacy rules |
| `evals/run.py` | Tests the checks and shows where they fail |

### What the phase 2 bot does with a reply

It is stricter than the form, because no person sees a raw comment.

- **Confidential, not anonymous.** The bot knows who replied, so nobody is asked twice. The name is not saved with the answer.
- Scores are saved with a team. Comments are saved separately, with no team, score or time.
- Names, emails, phone numbers and employee IDs are replaced before a comment is saved or sent to the AI.
- If someone gives themselves away ("I'm the only payroll analyst"), only the score is kept.
- If a comment sounds serious, it is not saved, and the person is told so and shown who to contact.

### Turn on phase 2

1. **Agree the rules.** Edit `config/settings.yaml`: the smallest group you will show, the support contacts, and the promise employees read before answering.
2. **Settle the serious comments with your legal and employee relations teams.** This version does not save them or tell anyone. In some places, a company that receives a report has to act on it, so this may be the wrong choice for you.
3. **Add your people.** Replace `data/people.csv`, including each person's Slack ID.
4. **Turn on Claude.** Use an account your company has approved for employee data.
   ```bash
   ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
   export PULSE_AI=claude
   python -m evals.run --live     # check its themes before you trust them
   ```
   The default model, `claude-opus-5-6`, keeps requests for 30 days. Check that with your privacy team, or set `PULSE_MODEL`.
5. **Turn on Slack.** Create a Slack app with the `chat:write` permission, Socket Mode and interactivity. Set `SLACK_BOT_TOKEN` and `SLACK_APP_TOKEN`, run `python -m pulse.slack_app` in one window, and use `PULSE_SEND=slack` with the commands above in another. Try it on yourself first.
6. **Plan the rollout before you announce it.** `plan_waves` in `pulse/effect.py` puts teams in a random order. Put each month's team scores in `data/team_scores.csv`.

## Limits

- The word lists are English only and easy to fool. Nicknames and people outside the company are not recognised.
- Someone may still recognise a colleague's writing style, which is why themes are never quotes.
- In phase 1, a form without names can't stop someone answering twice. The tool warns you when a department has more replies than people.
- Whoever can watch the database while replies arrive could work out who wrote what. Limit who has access.
- If sending stops in the instant between Slack accepting a message and us recording it, that one person gets it again.
- The check assumes waiting teams are unaffected. Meeting-free mornings may also free up people they work with, which would make the change look smaller than it is.
- People rate their own focus, and they know they got the change. A better mood about the survey can look like an effect.
- Small companies will get a wide range. With 36 teams of 12, ours was about 0.12 either way.

## Licence

MIT

# Pulse loop

A pulse survey that runs in Slack, turns comments into themes, and then checks whether the change you made afterwards worked.

![The demo: an employee answers in chat and sees what is saved](docs/screenshot.png)

Most survey tools stop at the results. This one covers the whole loop: **ask, listen, act, check.** It runs on your own AI account and keeps replies in your own database, so there is no survey vendor to add.

Everything here uses a made-up company. No real employer's data or code was used.

> **Not proven yet.** The Claude steps have not been run live, and the Slack part has not been run against a real workspace. Without a key, a scripted stand-in plays the AI so you can see everything else work.

## Try it

You need Python 3.12 or newer. No AI key and no Slack are needed.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pulse tour               # the whole loop in about 10 seconds
```

Then run it one step at a time. Close the terminal between steps if you like, because it remembers where it was.

```bash
python -m pulse reset
python -m pulse start "Do people have enough time to focus?"
python -m pulse approve            # HR approves the questions
python -m pulse pretend            # 325 made-up employees reply
python -m pulse close
python -m pulse approve            # HR approves the results
python -m pulse find "What do people say about meetings?"
python -m pulse effect             # did the change work?
```

`docs/index.html` is the same run as a web page. Open it in a browser.

## What we used, and whether it earned its place

| Tool | Its job here | Verdict |
|---|---|---|
| **LangGraph** | Remembers where the survey is while it waits days for replies and twice for HR's approval | Worth it. A plain script would need its own way to save and resume |
| **Evals** | Test our own checks with mistakes made on purpose | The most useful of the four. They showed where the rules fail |
| **Causal inference** | Separates the effect of the change from everything else that happened | Worth it, but only if you plan the rollout first |
| **RAG** | Finds comments for a follow-up question | Small job only. We don't use it to find themes |

We left out LangChain, a vector database and an agent that picks its own next step. Nothing here needed them.

## How it works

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
| `evals/run.py` | Tests the checks and shows where they fail |

## What we learned

Run `python -m evals.run` to get these numbers yourself. It takes about 20 seconds and needs no key. We wrote both the rules and the examples, and made some examples hard on purpose, so treat the scores as a list of weak spots, not as accuracy in real use.

**1. LangGraph saves everything, including what employees wrote.** It stores every step so it can resume. If comments pass through its state, they stay in that file too, even after you delete the replies. So comments never enter the state, and a test searches the saved file to prove it.

**2. Simple rules miss the comments that matter most.** Our word list caught 6 of 8 serious comments. It missed "He always finds a reason to put his hand on my back." So every employee sees where to get help, whatever they write.

**3. Search would have hidden a problem.** Asked "Are people burning out?", keyword search found none of the 9 comments about workload, because none used those words. Across nine questions, it found 30% of what a perfect top 10 would. All 65 comments fit in one AI request, so the themes step reads every one. Search that matches meaning should do better, but we haven't tested it.

**4. A before-and-after chart gave the change too much credit.** In our company the true effect is +0.35 points, because we set it. Before and after says +0.68. Comparing with teams still waiting says +0.46, with a likely range of +0.34 to +0.58. Over 300 made-up companies that method averages +0.35.

**5. Starting with last month's lowest-scoring teams spoils the test.** It feels fair, but a bad month usually improves by itself. The better method then averages +0.47 instead of +0.35, and its range holds the truth only 60% of the time. Pick the order at random, before you announce anything.

**6. Our checks can't tell if a theme is true.** They catch made-up amounts, copied quotes, names and themes with too few people: 6 of 7 kinds of planted mistake. They miss a theme that points to comments about something else. That needs a person, or a second AI that has itself been tested.

## What happens to a reply

- **Confidential, not anonymous.** The bot knows who replied, so nobody is asked twice. The name is not saved with the answer.
- Scores are saved with a team. Comments are saved separately, with no team, score or time.
- Names, emails, phone numbers and employee IDs are replaced before a comment is saved or sent to the AI.
- If someone gives themselves away ("I'm the only payroll analyst"), only the score is kept.
- If a comment sounds serious, it is not saved, and the person is told so and shown who to contact.
- Nothing is shown for fewer than 5 people. If a hidden group could be worked out from the total, the next smallest is hidden too.

## Use it in your company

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
- Whoever can watch the database while replies arrive could work out who wrote what. Limit who has access.
- If sending stops in the instant between Slack accepting a message and us recording it, that one person gets it again.
- The check assumes waiting teams are unaffected. Meeting-free mornings may also free up people they work with, which would make the change look smaller than it is.
- People rate their own focus, and they know they got the change. A better mood about the survey can look like an effect.
- Small companies will get a wide range. With 36 teams of 12, ours was about 0.12 either way.

## Licence

MIT

# Pulse loop

Run an employee pulse survey from Slack, without building a form. HR picks the questions and approves them, a bot messages each person, and Claude groups the comments into themes for HR to check. There is also a version with nothing to install on a server: you chat with Claude, and it works with any chat tool.

![Results of a practice run, with made-up replies](docs/results.png)

*A practice run. The company and its replies are made up, and these comments were grouped by keyword, not by AI. No real employer's data or code was used.*

> **What has been tested.** One person has tested this, and always with made-up replies. The Slack bot has run from start to finish in a real Slack workspace on Windows, including with Claude grouping the comments through Claude Code. The Claude Cowork version has completed runs on the sample company. **Not tested yet:** real employees answering, the bot with an employee export or an API key, or a real Microsoft or Google form. Automatic tests run on Windows, Mac and Linux, with a stand-in for Slack. Start with a practice run, then try a small group who know it's a test.

## Two ways to run it

| | In Claude Cowork | Slack bot |
|---|---|---|
| **Who sets it up** | HR, by installing a plugin | IT or a technical colleague, once |
| **HR's work for each survey** | Build a form from Claude's text, share the link, download the replies | Choose questions, approve, approve the results |
| **How employees get it** | A link in any chat tool or email | A direct message from the bot, with an Answer button |
| **Does it know who replied?** | No | Yes, until the survey closes, so it can remind people. Names aren't saved with answers |
| **Can HR read raw comments?** | Yes, in the form | No, unless someone opens the bot's file |
| **Best for** | Trying it, or companies without Slack | Regular surveys |

## The Slack bot

HR opens the app in Slack and presses **Start a survey**. They tick questions, change the wording, choose departments and approve. The bot messages each person, reminds the ones who haven't answered, closes on time, and gives HR a draft results page to approve.

### Try it alone, in about 10 minutes

A practice run sends the survey only to you, then adds made-up replies, with comments that fit the questions you picked. You need [Python 3.12 or newer](https://www.python.org/downloads/) and a Slack workspace where you can install apps. A new, free workspace works. You don't need an AI key.

1. On this page, choose **Code**, then **Download ZIP**. Unzip it. On Windows, right-click the file and choose **Extract All**, because it won't start from inside the zip.
2. **Windows:** open the folder and double-click `start.bat`. If Windows shows a warning, choose **More info**, then **Run anyway**. **Mac or Linux:** open a terminal in the folder and run `bash start.sh practice`.
3. Your browser opens a Slack page that creates the app with the right permissions. Choose your workspace, then **Create** and **Install**.
4. Paste the two tokens it asks for, from the app's settings page. Nothing shows as you paste. On Windows, paste with a right-click. It checks each one with Slack, then saves it in a file called `.env` on your computer. Don't share them.
   - The one starting `xoxb-` is under **OAuth & Permissions**.
   - The one starting `xapp-` is under **Basic Information**, then **App-Level Tokens**. Generate one with the scope `connections:write`.
5. Type the email you use in Slack. When it asks who should sort the comments, choose 1.
6. Once it says **Ready**, open **Pulse Survey** under Apps in Slack and press **Start a survey**. Keep the window open.

To remove everything, run it with `reset`, delete the folder, and delete the app at [api.slack.com/apps](https://api.slack.com/apps).

![Results by department in a practice run](docs/departments.png)

### Run a real one

`bash start.sh people.xlsx`, or `start.bat people.xlsx` on Windows, with an employee export that has work email, department and, ideally, name and status columns. The bot matches people to Slack by email and leaves out leavers, people on leave and contractors. You need at least 5 replies to see anything.

- The computer has to stay on while the survey is open, so a company would run it on a small server. If it stops, start it again and it carries on without messaging anyone twice.
- For the comments, a company should use its own Claude API key (choice 3 at setup). Choice 2 uses Claude Code with your own plan, and is for testing. Without AI, everything works except the themes.
- For choice 2, install [Claude Code](https://code.claude.com/docs/en/setup), type `claude` in a new window and sign in. To change your choice later, start with `--comments`, as in `start.bat --comments`.
- HR sees which departments score low, with a note when the gap could be chance, and which themes come only or mostly from one department. HR never sees the comments. A department is named beside a theme only if at least 5 of its comments clearly support it, at least 10 of its people replied, and it isn't nearly everyone there. No count is shown for it, so nobody can subtract.
- To do that, the bot saves each comment with its department, and tells employees so. That makes it easier for someone with access to the bot's file to guess who wrote what, so limit who can open it. When the survey closes, the department is erased wherever it has fewer than 5 comments. Claude isn't told any comment's department.
- A department with fewer than 10 people gets no results of its own. Its scores count in the company total. If it's the only small one, it is combined with the next smallest, so its score can't be worked out by subtracting. The practice company has a Legal team of 5 to show this.
- The bot's files don't hold names. Each person is a random code, not a hash, because anyone with the employee list could work out the same hash. One file links codes to Slack accounts so the bot can send messages and reminders. It is deleted when the survey closes. Answers and comments carry no code. The bot still has to read your employee list each time it starts, and Claude never sees it.
- The reminder goes out at 10:00 and the survey closes at 17:00, Monday to Friday, by the clock of the computer the bot runs on. It doesn't know about public holidays or other time zones.
- `reset` in place of the file name deletes every survey and reply.
- Before a real survey, agree the wording in `config/settings.yaml` and what happens to serious comments with your legal and employee relations teams. The bot doesn't save those comments or tell anyone. It shows the person who to contact. In some places, a company that receives a report has to act on it.

### What LangGraph does here

It keeps the survey's place for days, through restarts. It also makes the order fixed: there is no path to sending except through HR's approval. If themes fail the checks, it sends them back to Claude, up to three times. It doesn't talk to Slack, pick questions or write themes. Ordinary code and Claude do those.

## In Claude Cowork: install it and run it

You need a paid Claude plan with Cowork, your company's approval to use employee data in Claude, and Microsoft Forms or Google Forms.

1. In Claude, open **Customize**, then **Plugins**, then **Add**, then **Add marketplace**, and enter `Falconanalytics-ai/pulse-loop`. Install **pulse-survey**. Or download [pulse-survey-plugin.zip](pulse-survey-plugin.zip) and choose **Upload plugin**.
2. Start a Cowork task and type: **Show me a pulse survey with the sample company.**
3. When you're ready for a real one, attach your employee export and type: **Help me run a pulse survey.**

| Step | What Claude does | What you do |
|---|---|---|
| 1. Employee list | Finds the right columns, leaves out leavers, people on leave and repeats, merges small departments | Attach the export. Only names, department and status are needed. Or type headcounts and share no employee list |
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

## Questions your company will ask

**Why not use our survey vendor?** If you have one that works, keep it. You get tested questions, benchmarks, trends and manager dashboards that this doesn't have. This is for teams without one, or for a quick question between big surveys.

**Why not just a form, then?** For ten replies, a form is enough. This adds the parts people skip: checking the wording, hiding small groups, telling a real gap from chance, and reading every comment.

**Do we have to upload an employee list?** No. You can type headcounts by department instead. The trade-off is that names in comments can't be looked up. The tool then removes words that look like names, and some will slip through.

**What does Claude see?** Counts, your questions, and comments after the name step. The scripts read the employee list and the raw replies, and Claude is told not to open them. That is an instruction, not a lock. Any file you attach is still stored with your session.

**Is our data used to train AI?** [Not by default on Team and Enterprise plans](https://privacy.claude.com/en/articles/7996868-is-my-data-used-for-model-training). Personal plans [have different terms](https://www.anthropic.com/news/updates-to-our-consumer-terms), so don't use one for employee data.

**Is it anonymous?** No, it's confidential. The person running the form can read each comment next to its department and the time it came in. In a small team, they may guess who wrote it. The form text tells employees this, and that AI helps group comments.

**Why a minimum of 5?** It's a common default for scores, including in [Viva Glint](https://learn.microsoft.com/en-us/viva/glint/setup/manage-confidentiality-thresholds). Glint's default for comments is 10. We never show comments, only themes backed by at least 5 of them.

**Can someone reply twice?** Microsoft Forms can [limit people to one reply without recording names](https://techcommunity.microsoft.com/t5/Microsoft-Forms-Blog/Allow-authenticated-but-anonymous-responses-with-one-response/ba-p/200379). Google Forms can only do it by making people sign in. The tool warns you if a department has more replies than people, but it can't spot a few extra.

**Are the questions validated?** No. We wrote them in plain words and checked them for common faults. Use your own tested questions if you have them, and don't compare these scores with outside benchmarks.

**Can we trust the themes?** Check them. Across three runs on the same sample, one theme was counted as 5, 7 and 9 comments. The tool now shows a range and lists the unclear comments for you to settle. We haven't measured whether that makes runs agree more.

**What if few people reply?** The results page says how many didn't, and that they may feel differently. It can't correct for that.

**What about serious comments?** They're set aside by reply number for HR to read. The word list is simple and misses some, so someone must read the raw comments, and your legal and employee relations teams should agree what happens next.

**Can we compare with last time?** Not yet. Each survey stands alone.

**Does it work in other languages?** Not safely. The checks for names, serious comments and wording are in English.

**Do we need legal advice?** Ask before you use it, above all where you have a works council or staff in several countries. It reports on groups and doesn't score individuals, but that doesn't settle the question.

## The three phases

| Phase | For | What it adds | Built with | State |
|---|---|---|---|---|
| **1. Ask and listen** | HR, no technical help | A survey run from a chat with Claude | Claude plugin, a form | Ready to try on the sample |
| **2. Run by itself** | A company that surveys regularly | A Slack bot: direct messages, answers inside Slack, no form, reminders | LangGraph, Slack, Claude | Ready to try in a test workspace |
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

These come from testing phases 2 and 3 on the made-up company. Run `python -m evals.run` to get these numbers yourself. It takes about 30 seconds and needs no key. We wrote both the rules and the examples, and made some examples hard on purpose, so treat the scores as a list of weak spots, not as accuracy in real use.

**1. LangGraph saves everything, including what employees wrote.** It stores every step so it can resume. If comments pass through its state, they stay in that file too, even after you delete the replies. So comments never enter the state, and a test searches the saved file to prove it.

**2. Simple rules miss the comments that matter most.** Our word list caught 6 of 8 serious comments. It missed "He always finds a reason to put his hand on my back." So every employee sees where to get help, whatever they write.

**3. Search would have hidden a problem.** Asked "Are people burning out?", keyword search found none of the 9 comments about workload, because none used those words. Across nine questions, it found 30% of what a perfect top 10 would. All 65 comments fit in one AI request, so the themes step reads every one. Search that matches meaning should do better, but we haven't tested it.

**4. A before-and-after chart gave the change too much credit.** In our company the true effect is +0.35 points, because we set it. Before and after says +0.68. Comparing with teams still waiting says +0.46, with a likely range of +0.34 to +0.58. Over 300 made-up companies that method averages +0.35.

**5. Starting with last month's lowest-scoring teams spoils the test.** It feels fair, but a bad month usually improves by itself. The better method then averages +0.47 instead of +0.35, and its range holds the truth only 60% of the time. Pick the order at random, before you announce anything.

**6. Our checks can't tell if a theme is true.** They catch made-up amounts, copied quotes, names and themes with too few people: 6 of 7 kinds of planted mistake. They miss a theme that points to comments about something else. That needs a person, or a second AI that has itself been tested.

**7. Make the AI account for every comment.** In two runs on the same sample, one counted 5 comments about workload and the other counted 9. Now each comment has to go in a theme or on a "not in a theme" list, and the report refuses if one is missing.

**8. Show the doubt instead of hiding it.** A third run counted 7. Five comments clearly say there is too much work, and four more could be read either way, such as "Skipping lunch is normal here now." So Claude must write down what counts before it counts, and list the unclear comments for HR to settle. Until then the page shows "5 to 9". We haven't yet measured how much this steadies the counts from run to run.

## For developers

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
  A[HR chooses questions in Slack] --> B{Check}
  B --> C([HR approves])
  C -- change it --> B
  C --> D[Message each person]
  D --> E([Wait for replies])
  E -- halfway --> R[Remind] --> E
  E -- time is up --> F[Claude finds themes]
  F --> G{Check}
  G -- problems --> F
  G --> H([HR approves])
  H --> I[Final page]
  I --> J[Try a change in waves]
  J --> K[Did it work?]
```

Rounded steps wait for a person. After three failed checks, the themes are left out. In the terminal version, Claude can also draft the questions. The last two steps are separate from the LangGraph workflow, because they happen over months.

Read the code in this order. Each file starts with what it does and why.

| File | What it does |
|---|---|
| `pulse/graph.py` | The workflow, step by step |
| `pulse/checks.py` | The rules for questions, comments and themes. No AI |
| `pulse/store.py` | Where replies are kept, and what is deliberately not kept |
| `pulse/ai.py` | The only file that talks to Claude |
| `pulse/effect.py` | Did the change work? |
| `pulse/search.py` | Finds comments that match a question |
| `pulse/bot.py` | The Slack bot: connects Slack, the workflow and the saved replies |
| `pulse/slack_views.py` | Every message and window people see in Slack |
| `pulse/plugin.py` | Reuses the Cowork plugin's checks and results page |
| `plugin/` | Phase 1. `SKILL.md` holds the conversation, and `scripts/` the counting and privacy rules |
| `evals/run.py` | Tests the checks and shows where they fail |

### What the phase 2 bot does with a reply

It is stricter than the form, because no person sees a raw comment.

- **Confidential, not anonymous.** The bot knows who replied, so nobody is asked twice. The name is not saved with the answer.
- Scores are saved with a department. Comments are saved separately, with a department but no score, code or time. When the survey closes, the department is erased wherever it has fewer than 5 comments.
- Names, emails, phone numbers and employee IDs are replaced before a comment is saved or sent to the AI.
- If someone gives themselves away ("I'm the only payroll analyst"), only the score is kept.
- If a comment sounds serious, it is not saved, and the person is told so and shown who to contact.

## Limits

- The word lists are English only and easy to fool. Nicknames and people outside the company are not recognised.
- Someone may still recognise a colleague's writing style, which is why themes are never quotes.
- Whoever can watch the bot's files while replies arrive could work out who wrote what. Limit who has access.
- In phase 1, a Google form without sign-in can't stop someone answering twice. The tool warns you when a department has more replies than people.
- If sending stops in the instant between Slack accepting a message and us recording it, that one person gets it again.
- The check assumes waiting teams are unaffected. Meeting-free mornings may also free up people they work with, which would make the change look smaller than it is.
- People rate their own focus, and they know they got the change. A better mood about the survey can look like an effect.
- Small companies will get a wide range. With 36 teams of 12, ours was about 0.12 either way.

## Licence

MIT

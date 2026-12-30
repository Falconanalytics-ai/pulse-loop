"""Sends the survey as a Slack direct message and saves the replies.

    export SLACK_BOT_TOKEN=xoxb-...   # permission: chat:write
    export SLACK_APP_TOKEN=xapp-...   # permission: connections:write, with Socket Mode turned on
    python -m pulse.slack_app         # leave it running while a survey is open

Socket Mode means Slack never needs to reach into your network. The Slack ID of each person goes in
the slack_id column of data/people.csv. Not yet run against a real Slack workspace.
"""
import os

from pulse import SETTINGS


def message(survey, questions):
    """The survey, as Slack's message blocks."""
    def text(t):
        return {"type": "plain_text", "text": t}
    options = [{"text": text(t), "value": str(n)} for n, t in
               enumerate(["1  Strongly disagree", "2  Disagree", "3  Neither", "4  Agree", "5  Strongly agree"], 1)]
    return [
        {"type": "section", "text": text("A one-minute pulse survey")},
        {"type": "input", "block_id": "score", "label": text(questions[0]),
         "element": {"type": "radio_buttons", "action_id": "score", "options": options}},
        {"type": "input", "block_id": "comment", "optional": True, "label": text(questions[1]),
         "element": {"type": "plain_text_input", "action_id": "comment", "multiline": True, "max_length": 1000}},
        {"type": "context", "elements": [text(SETTINGS["promise"])]},
        {"type": "actions", "elements": [{"type": "button", "action_id": "send_reply", "style": "primary",
                                          "text": text("Send"), "value": survey}]},
    ]


def thanks(kind):
    """What the employee sees next. Everyone sees the support line, so seeing it reveals nothing."""
    first = {"ok": "Thank you. Your answer is saved without your name.",
             "hold": "Thank you. Your score is saved. Your comment could have identified you, so it was not kept.",
             "urgent": "Thank you for telling us. Your comment sounds serious and this survey is the wrong place for it, so it "
                       "was not saved and nobody has been told. Please contact someone directly.",
             "already": "You have already answered this one, so nothing changed."}[kind]
    return f"{first}\n\n{SETTINGS['support']}"


def handle_reply(body, store, by_slack_id):
    """Turn Slack's payload into a saved reply. Return the text to show, or None if no score was picked."""
    values = body["state"]["values"]
    picked = values["score"]["score"].get("selected_option")
    person = by_slack_id.get(body["user"]["id"])
    if not picked or not person:
        return None
    comment = values["comment"]["comment"].get("value") or ""
    return thanks(store.reply(body["actions"][0]["value"], person, int(picked["value"]), comment))


def sender(client, people):
    slack_id = {p["id"]: p["slack_id"] for p in people}

    def send(person, survey, questions):
        client.chat_postMessage(channel=slack_id[person], text="A one-minute pulse survey", blocks=message(survey, questions))
    return send


def main():
    from slack_bolt import App
    from slack_bolt.adapter.socket_mode import SocketModeHandler

    from pulse.__main__ import open_store
    app, store = App(token=os.environ["SLACK_BOT_TOKEN"]), open_store()
    by_slack_id = {p["slack_id"]: p["id"] for p in store.people.values() if p["slack_id"]}

    @app.action("send_reply")
    def on_send(ack, body, respond):
        ack()
        text = handle_reply(body, store, by_slack_id)
        if text:
            respond(text=text, replace_original=True)       # the answer also disappears from the chat
        else:
            respond(text="Please pick a score first.", replace_original=False)

    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()


if __name__ == "__main__":
    main()

<div align="center">

<img src="static/icon.png" alt="" width="120">

# Anime Voice Guesser

_Hear the voice. Name the character, or the voice actor behind it._

![License: MIT](https://img.shields.io/badge/license-MIT-blue)
![Python 3](https://img.shields.io/badge/python-3-3776AB)
![Flask 3](https://img.shields.io/badge/flask-3-000000)
![Languages](https://img.shields.io/badge/UI-EN%20%7C%20JA%20%7C%20ID-ff69b4)

</div>

A listening quiz for anime fans. A voice line plays, short at first and longer
with every wrong guess, and the earlier you answer, the more you score. After
each answer the game shows the original scene.

Every voice line comes from the community and is checked by a human before it
reaches the game.

## Play

- **Guess the character** or **Guess the voice actor**.
- **Classic**: 10 questions. **Infinity**: keep going until 5 wrong answers, with
  a public leaderboard.
- Original Japanese audio and dubs, with separate leaderboards for dubs.
- After each answer: the scene, the voice actor's photo and a link to their blog.

## Contribute

Sign in with Google, pick a video on your own device and mark the line. The
browser cuts the clip itself, so the full episode is never uploaded. The voice
line keeps its original audio as lossless FLAC.

Every submission waits for review. If it is turned down, **My submissions**
shows the reason, and you can fix it and send it again in one click.

## Run it locally

```bash
pip install -r requirements.txt
python app.py
```

Open <http://localhost:5000>. Without a database the game runs on built-in
sample questions. Sign-in, contributions and the admin pages need the settings
listed in [`.env.example`](.env.example).

## Built with

Flask, Supabase, and plain HTML, CSS and JavaScript. No frontend framework and
no build step.

## Content policy

Clips are short excerpts shared to celebrate voice acting. Full episodes are
never uploaded. Rights holders who want something removed can use the support
address in the site's footer.

## License

The code is [MIT](LICENSE). Anime clips, voice recordings, character names and
voice actor photos belong to their respective rights holders.

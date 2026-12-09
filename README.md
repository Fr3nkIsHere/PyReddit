# Important!
Because i want to make a good client for Reddit in python, PyReddit will be rewritten in this branch

# PyReddit

A Reddit Client in Python for Terminals

!["PyReddit Execution"](/media/PyReddit-1.gif "PyReddit Execution")

# Why?

I created this tool first because I had nothing to do, but most importantly
because I want to create something unique in my favorite language: [Python](https://python.org)🐍. 

# How to use it?

- Install Python 3.12 or above (to see your python version write on your terminal) 
    ```python3 --version``` or ```python --version```
- Download the last [Release](https://github.com/Fr3nkIsHere/PyReddit/releases) or clone this repository
- Install the libraries: ```pip install -r requirements.txt```
- To be able to use all the features you need to install [ffmpeg](https://ffmpeg.org/) (`ffmpeg` and `ffprobe`, for the videos)
- Start it from the folder of the project: ```python src/Main.py```

## Login

Create a *script* app in [old.reddit.com/prefs/apps](https://old.reddit.com/prefs/apps/) with `http://localhost:8080`
as redirect uri, then write its ID and secret in a file `.env` in the folder of the project:

```
CLIENT_ID=...
CLIENT_SECRET=...
```

The first time PyReddit gives you a link to authorize it in the browser, then it adds the `TOKEN` to `.env` by itself.

# TODO list

- <del>Search a Subreddit
- Post time index (for now only globally)
- <del>Better Video & Sound</del> _NB: yes, i know about video and audio desync_
- Better Search Index
- Post view
- Search a User
- More personalization

## Credits to:

For the Reddit API requests:
- [Praw](https://github.com/praw-dev/praw)
- [Requests](https://github.com/psf/requests) (images, GIFs and videos)

For the frontend App:
- [Textual](https://github.com/Textualize/textual)
- [Rich](https://github.com/Textualize/rich)
- [textual-image](https://github.com/lnqs/textual-image) (images with the kitty graphics protocol, or half cells)
- [Pillow](https://github.com/python-pillow/Pillow)

For The Multimedia requests:
- [FFmpeg](https://ffmpeg.org/) (videos and their sound)

For the login:
- [python-dotenv](https://github.com/theskumar/python-dotenv)

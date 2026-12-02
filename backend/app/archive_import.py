"""Find the importable files inside a full export archive (.zip).

Each platform's official export is a zip with many files: only the ones a
parser knows are read, the rest (media, settings, logs) are skipped.
"""

import fnmatch
import json
import zipfile
from pathlib import PurePosixPath

# (parser id, glob on the lowercased file name, required lowercased path fragment or None)
RULES = [
    ("twitter_likes", "like.js", None),
    ("twitter_likes", "like-part*.js", None),
    ("twitter_tweets", "tweets.js", None),
    ("twitter_tweets", "tweet.js", None),
    ("twitter_tweets", "tweets-part*.js", None),
    ("twitter_bookmarks", "bookmark.js", None),
    ("facebook_likes", "likes_and_reactions*.json", None),
    ("facebook_comments", "comments.json", "comments_and_reactions"),
    ("facebook_pages", "pages_you've_liked.json", None),
    ("facebook_posts", "your_posts__check_ins__photos_and_videos*.json", None),
    ("facebook_group_posts", "group_posts_and_comments.json", None),
    ("facebook_group_comments", "your_comments_in_groups.json", None),
    ("facebook_other_pages", "posts_on_other_pages_and_profiles.json", None),
    ("instagram", "liked_posts.json", "your_instagram_activity"),
    ("youtube_history", "watch-history.json", "youtube"),
    ("youtube_likes_json", "likes.json", "youtube"),
    ("youtube_likes_csv", "likes.csv", "youtube"),
    ("youtube_comments", "my-comments.html", "youtube"),
    ("linkedin_reactions", "reactions.csv", None),
    ("linkedin_comments", "comments.csv", "linkedin"),
    ("linkedin_shares", "shares.csv", None),
    ("linkedin_saved", "saveditems.csv", None),
    ("linkedin_saved", "saved_items.csv", None),
    ("reddit", "post_votes.csv", None),
    ("reddit", "saved_posts.csv", None),
]

MAX_FILE_SIZE = 500 * 1024 * 1024  # skip anything bigger: never a likes file


def _conversations_parser(text: str) -> str | None:
    """ChatGPT and Claude both export conversations.json: tell them apart by content."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    first = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else {}
    if "mapping" in first:
        return "chatgpt"
    if "chat_messages" in first:
        return "claude"
    return None


def _match(path: str, archive_name: str) -> str | None:
    p = PurePosixPath(path)
    name = p.name.lower()
    # The archive's own name counts as part of the path ("Basic_LinkedInDataExport_….zip")
    where = f"{archive_name}/{path}".lower()
    for parser_id, pattern, fragment in RULES:
        if fnmatch.fnmatch(name, pattern) and (fragment is None or fragment in where):
            return parser_id
    return None


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _identify(path: str, context: str, size: int, read):
    """Return (parser_id, text) if a parser can read this file, else None.

    context is prepended to the path for matching (archive or folder name);
    read() returns the file's bytes and is only called for candidate files.
    """
    name = PurePosixPath(path).name
    if size > MAX_FILE_SIZE or name.startswith(".") or path.startswith("__MACOSX/"):
        return None
    parser_id = _match(path, context)
    if parser_id is None and name.lower() != "conversations.json":
        return None
    text = _decode(read())
    if parser_id is None:
        parser_id = _conversations_parser(text)
        if parser_id is None:
            return None
    return parser_id, text


def find_importable_files(zf: zipfile.ZipFile, archive_name: str):
    """Yield (path, parser_id, text) for each file of the archive a parser can read."""
    for info in zf.infolist():
        if info.is_dir():
            continue
        found = _identify(info.filename, archive_name, info.file_size, lambda: zf.read(info))
        if found:
            yield (info.filename, *found)


def identify_loose_file(path: str, context: str, size: int, read):
    """Same as for an archive member, for an export already extracted in a folder."""
    return _identify(path, context, size, read)

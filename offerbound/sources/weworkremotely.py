from offerbound.sources.feed import fetch_feed

NAME = "weworkremotely"
LABEL = "We Work Remotely"
HOME = "https://weworkremotely.com"
TOS_NOTE = "Public RSS feed"
FEEDS = (
    "https://weworkremotely.com/categories/remote-programming-jobs.rss",
    "https://weworkremotely.com/categories/remote-back-end-programming-jobs.rss",
)

def fetch():
    return [j for url in FEEDS for j in fetch_feed(url, NAME, LABEL)]

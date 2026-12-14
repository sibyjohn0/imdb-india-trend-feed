# IMDb India trend feed

Free public signals for the IMDb India Trend Desk, refreshed every 15 minutes by GitHub Actions.

Sources: Google News search feeds in English, Hindi, Tamil, Telugu, Malayalam, Kannada, Marathi and Bengali; Google Trends India; YouTube's India trending chart (Film, Music, Entertainment) with views-per-hour between runs; top Reddit posts from Indian film subreddits.

Output: `data/latest.json`. These are leads, not facts: open the source before using anything.

Setup: add a repository secret named `YT_API_KEY` (Settings → Secrets and variables → Actions). Without it the YouTube part is skipped and everything else still runs.

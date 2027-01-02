# Live page updates

Evidence for CLD-042, 2027-01-02. **Verdict: not worth building. It would save almost nothing, and a simple version could block the kill switch.**

"Live updates" means the server keeps a connection open and pushes changes, instead of the page asking again every 30 seconds.

## What the Home page costs now

Measured on the real server code with 5,000 saved portfolio values and the bot stopped:

| Request | Size | Time | Times an hour |
| --- | --- | --- | --- |
| Bot status | 0.8 KB | 1 ms | 120 |
| Portfolio chart | 32 KB | 9 ms | 12 |
| Suggested next steps | 0.2 KB | 1 ms | 12 |
| Stock idea | under 0.1 KB | 1 ms | 12 |

One open page costs about half a megabyte and a quarter of a second of work an hour. None of these requests goes to Robinhood.

## What it would risk

- The server answers with 8 threads, and an open connection keeps one busy. With 7 held open the kill switch answered in 3 ms. **With 8 it did not answer within 3 seconds.** Every open tab would hold one.
- Avoiding that needs a different kind of server, or a limit on connections with the old way as a fallback.

## What it would gain

News up to 30 seconds sooner. In a daily style the bot decides once a day, so there is rarely anything to show. Trades and halts already arrive as notifications when a channel is set up (ENG-001).

Look at this again only if the page must show prices by the second, or many people use one server.

**Limits:** measured on a development machine, not on Render, where requests are slower but just as small. Script: `live.py` in the project's shared files, with the output in `live.txt`.

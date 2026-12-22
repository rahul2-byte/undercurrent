# 0023: A public demo made of saved answers

Date: 2026-12-22. Status: accepted.

## Problem

The site needs a 4 GB database, a trained model and a computer that never sleeps. Someone reading the project page should be able to click through it without any of that.

## Decision

`scripts/build_demo.py` builds the site in a demo mode and saves the API's answer to every request its pages can make. The result, `web/dist-demo`, is about 11,000 plain files (164 MB) that any static host can serve. The board shows the December replay, and a line under the menu says so.

- Pages reachable from the front pages are saved, not all 22,000 wallets and every market. Search, filters and further pages need the database, so they are hidden.
- Wallet addresses and transaction hashes are replaced by made-up ones, the same one everywhere, with a random key that is thrown away. The site scores wallets as "unusual", and a public page should not put that next to a real address.
- Folder paths of the computer that made the files are removed.

## Limits

This hides addresses from readers and search engines, not from someone determined: times, block numbers and amounts are real, and the blockchain is public, so a trade can be looked up. Removing those too would leave nothing to check the results against.

It is a snapshot. New results need a new build.

## Check

147 pages of every type opened without an error or a request to another site. None of the 45,000 addresses and hashes in the files, other than public market ids, occurs in the database.

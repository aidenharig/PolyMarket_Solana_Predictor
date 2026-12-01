# TASK_04_FARCASTER_NODE_MAP.md

## Objective
Build the Farcaster algorithmic node traversal module (`src/ingestion/farcaster_node_map.py`). This script uses the Neynar API to identify high-reputation crypto developers/quants and maps their recent activity to discover the highest-density "smart money" channels.

## Implementation Requirements
The Lead Engineer must implement the following logic:

1. **Node Discovery (User Search):**
    * Use `NEYNAR_API_KEY` to hit the Neynar V2 `/farcaster/user/search` endpoint.
    * Query terms to loop through: `['solana', 'defi', 'quant', 'trader']`.
    * **Filter:** Strictly retain users who possess `power_badge: true`. (The power badge is Farcaster's on-chain anti-sybil mechanism, ensuring we are only tracking real, highly capitalized, or highly active human developers/traders).
    * Deduplicate the results and isolate the top 150 unique power users.

2. **Edge Traversal (Cast Scraping):**
    * For each of the 150 power users, hit the Neynar V2 `/farcaster/cast/user` (or equivalent endpoint for fetching a user's recent casts).
    * Pull the 50 most recent casts per user.
    * Extract the `parent_url` from each cast. (In Farcaster, the `parent_url` represents the specific channel the cast was posted in, e.g., 'chain://eip155:8453/erc721:0x4db...').

3. **Graph Aggregation (Channel Ranking):**
    * Filter out empty `parent_url` strings (which represent casts on the main feed rather than in a specific channel).
    * Aggregate the data to calculate:
        * `channel_id` (the parent_url)
        * `total_casts` (how much volume is generated here)
        * `unique_power_users` (how many of our 150 targeted nodes post here)
    * Rank the channels primarily by `unique_power_users` to find density, then by `total_casts`. 

4. **Output & Resilience:**
    * Implement strict exponential backoff for 429 rate limits, as Neynar's free tier is sensitive to rapid sequential requests.
    * Save the top 20 ranked channels to `data/interim/farcaster_target_hubs.csv`.

## Acceptance Criteria
* The script successfully paginates/loops through the Neynar API without crashing from rate limits.
* The output CSV provides a clear mathematical ranking of the most densely populated smart-money hubs.
// Every technical word the site uses, in plain language, in one place. <Term> shows an entry
// next to the word; the Guide page lists them all. `plain` must make sense without any other entry.
export interface Entry {
  name: string;
  plain: string;
  example?: string;
}

export const GLOSSARY = {
  market: {
    name: "Market",
    plain: "One yes/no question people bet on, such as \"Will X win the election?\". Each market trades two tokens, YES and NO; the winning one pays $1.",
  },
  yes: {
    name: "YES price",
    plain: "What one YES token costs, from 0¢ to 100¢. It reads like a probability: 63¢ means traders put the chance at about 63%.",
  },
  wallet: {
    name: "Wallet",
    plain: "A public blockchain address that trades. One person can own many wallets, and this project cannot tell which belong together.",
  },
  order: {
    name: "Taker order",
    plain: "An order that traded immediately against offers already waiting. The waiting side is the maker. One order can be filled in many small pieces, called fills.",
  },
  move: {
    name: "Price move",
    plain: "A price change that is unusually large for that particular market, judged against its own recent ups and downs.",
  },
  information: {
    name: "Lasting move",
    plain: "At least 30% of the move was still there 6 hours later. The code calls this kind \"information\". It does not mean anyone knew anything.",
  },
  reverted: { name: "Fell back (reverted move)", plain: "Less than 30% of the move was left 6 hours later: the price mostly went back." },
  resolution: { name: "Market settling (resolution move)", plain: "The question got its answer, so the price ran to 0¢ or 100¢ and stayed there." },
  pp: { name: "Percentage point (pp)", plain: "A plain difference between two percentages or prices.", example: "From 60¢ to 75¢ is +15 pp." },
  logit: {
    name: "Log-odds (logit)",
    plain: "A scale that stretches prices near 0¢ and 100¢, where a small change means a lot. Going from 97¢ to 99¢ is a bigger step in log-odds than going from 50¢ to 52¢.",
    example: "Near 50¢, 0.4 log-odds is about 10 points.",
  },
  z: { name: "z-score", plain: "How many times larger a change is than the market's normal wobble. The detector needs at least 6.", example: "z = 20 means twenty times the usual." },
  kept: { name: "Kept after 6 h", plain: "How much of the move was still there 6 hours after it ended. 100% means all of it, 0% means the price went all the way back." },
  unusual: {
    name: "Unusual score",
    plain: "How far an order is from typical orders, given its size, how it was filled and the wallet's history. \"Top 1%\" means 99% of orders look more ordinary. It does not predict price moves.",
  },
  premove: {
    name: "Pre-move score",
    plain: "The model's estimate that a lasting move in the same direction starts within 6 hours. Testing showed it reads how busy the market is, not the order itself.",
  },
  markout: {
    name: "6 h markout",
    plain: "Where the price went in the 6 hours after an order, counted in the order's own direction. Positive means the price moved the trader's way.",
  },
  edge: {
    name: "Edge",
    plain: "A wallet's average 6 h markout, with bigger orders counting more. It is pulled toward the average of all wallets when the evidence is thin, so that a lucky short history does not win. Measured in log-odds, not dollars.",
  },
  edgeAdj: {
    name: "Edge after price",
    plain: "A wallet's edge after taking out what the average order at the same buying price got. Above zero means it did better than the price it paid would suggest. It is not profit, and a wallet can be above that average without gaining anything itself.",
    example: "If orders bought at 90¢ get +0.25 on average and a wallet buying at 90¢ gets +0.30, it did +0.05 better.",
  },
  qvalue: {
    name: "q-value",
    plain: "A luck check that allows for testing thousands of wallets at once. If you pick every wallet with q below 0.1, up to about 1 in 10 of them is still expected to be luck.",
  },
  ci: { name: "95% interval", plain: "The range of values that fit the data. A short line is a precise estimate. If two ranges overlap a lot, do not read much into the difference." },
  recall: { name: "Share found (recall)", plain: "Of all the things that should be found, the share that was found." },
  prauc: {
    name: "PR-AUC",
    plain: "How well a score puts rare events at the top of a list. A random order scores the base rate, so what matters is how many times better than that a model is.",
  },
  rocauc: { name: "ROC-AUC", plain: "Pick one real case and one ordinary case: the chance that the score ranks the real one higher. 0.5 is a coin flip, below 0.5 is worse than guessing." },
  baseline: { name: "Simple alternative (baseline)", plain: "The easy method anyone could write in a few lines. A model is only worth having if it beats this." },
  injection: { name: "Planted test", plain: "Nobody publishes a list of true cases, so we hide patterns of known size in real data and count how many the detector finds." },
  nulltest: { name: "Nothing-happened test (null)", plain: "Data rebuilt so that there is nothing to find. Every alarm on it is a false alarm." },
  placebo: { name: "Placebo", plain: "The same measurement at another time, here one week earlier, to see how often the result appears by chance." },
  wash: {
    name: "Wash-like volume",
    plain: "Trades where the same tokens go back and forth between a few wallets, so nobody's position changes. It describes a pattern in the trades, never anyone's intent.",
  },
  roundtrip: { name: "Round trip", plain: "Two wallets pass the same tokens back and forth at about the same price." },
  ring: { name: "Ring", plain: "Three or more wallets pass tokens around until they return to where they started." },
  linked: { name: "Linked wallets", plain: "Wallets that place same-direction orders within seconds of each other, in several markets, far more often than chance. A link is a correlation, not proof of one owner." },
  cancellation: { name: "Cancellation", plain: "How completely the flows cancel out. 1.00 means nobody ends up holding anything new." },
  drift: { name: "Drift (PSI)", plain: "How different recent data looks from the data the models learned from. 0 means the same." },
  focus: { name: "Focus market", plain: "Every market except the very short crypto \"Up or Down\" ones, which are so many that they would bury everything else." },
  split: {
    name: "Train / test",
    plain: "\"Train\" rows were used to build the model, so their scores flatter it. Only \"test\" rows, from a later period, are a fair result.",
  },
} as const satisfies Record<string, Entry>;

export type TermKey = keyof typeof GLOSSARY;

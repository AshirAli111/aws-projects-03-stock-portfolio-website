# AWS Project 3: Serverless Stock Portfolio Website

A personal stock portfolio website on AWS. Anyone with the link can view your holdings,
live prices and gain/loss. Only you (with a secret admin token) can add or remove holdings.

CDK v2 / TypeScript infrastructure. All application logic is in the Python 3.12 Lambda
(`lambdas/stock_portfolio.py`, UI in `lambdas/dashboard.html`), not in the stack.

## Architecture

```
Browser -> Lambda Function URL -> Lambda (Python 3.12) -> Finnhub (live prices)
                                        |
                                        +-> DynamoDB (holdings)
```

## Routes

| Method | Path | Access |
|---|---|---|
| GET | `/` | Public: portfolio website |
| GET | `/api/portfolio` | Public: holdings, live prices, totals |
| GET | `/api/session` | Admin: checks the token |
| POST | `/api/holdings` | Admin: add/update `{symbol, shares, buyPrice}` |
| DELETE | `/api/holdings/{SYMBOL}` | Admin: remove a holding |

Admin routes need the header `x-admin-token: <your token>`. The website sends it for you
after you unlock "Owner mode".

## Run, test, deploy

```bash
npm install
npm run build
npm test                 # CDK tests (Jest)
npm run test:lambda      # Lambda unit tests (Python, no AWS needed)

npx cdk bootstrap -c adminToken=<your-secret> -c finnhubApiKey=<your-key>   # first time only
npx cdk diff   stock-portfolio-stack -c adminToken=<your-secret> -c finnhubApiKey=<your-key>
npx cdk deploy stock-portfolio-stack -c adminToken=<your-secret> -c finnhubApiKey=<your-key>
```

- `adminToken`: a secret you choose, at least 12 characters. Do not commit it.
- `finnhubApiKey`: a free key from https://finnhub.io (sign up, then copy the key from the dashboard).
- Both can also be set as environment variables: `PORTFOLIO_ADMIN_TOKEN` and `FINNHUB_API_KEY`.
- The deploy prints `PortfolioUrl`.

## Notes

- Prices come from Finnhub (free key). The free plan covers US stocks and ETFs, so use plain US
  tickers like `AAPL`, `TSLA`, `BRK-B`. Prices may be delayed and are cached for 60 seconds.
- The holdings table is retained if you destroy the stack, so delete it by hand if you want it gone.
- The admin token is stored as a Lambda environment variable, which is fine for a personal
  project. For anything larger, move it to AWS Secrets Manager.
- Your holdings are visible to anyone who has the URL.
- Personal tracking only, not financial advice.

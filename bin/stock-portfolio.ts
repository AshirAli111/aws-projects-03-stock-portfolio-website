#!/usr/bin/env node
import * as cdk from 'aws-cdk-lib';
import { StockPortfolioStack } from '../lib/stock-portfolio-stack';

const app = new cdk.App();

// Secret used to add/remove holdings. Pass it at deploy time, never commit it:
//   npx cdk deploy stock-portfolio-stack -c adminToken=<your-secret>
// or set the PORTFOLIO_ADMIN_TOKEN environment variable.
const adminToken: string =
  app.node.tryGetContext('adminToken') ?? process.env.PORTFOLIO_ADMIN_TOKEN ?? '';

// Free Finnhub API key for live prices (https://finnhub.io), passed the same way:
//   -c finnhubApiKey=<your-key>   or the FINNHUB_API_KEY environment variable.
const finnhubApiKey: string =
  app.node.tryGetContext('finnhubApiKey') ?? process.env.FINNHUB_API_KEY ?? '';

new StockPortfolioStack(app, 'stock-portfolio-stack', {
  adminToken,
  finnhubApiKey,
  env: {
    account: process.env.CDK_DEFAULT_ACCOUNT,
    region: process.env.CDK_DEFAULT_REGION ?? 'us-east-1',
  },
});

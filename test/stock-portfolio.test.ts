import * as cdk from 'aws-cdk-lib';
import { Template } from 'aws-cdk-lib/assertions';
import { StockPortfolioStack } from '../lib/stock-portfolio-stack';

describe('StockPortfolioStack', () => {
  const app = new cdk.App();
  const stack = new StockPortfolioStack(app, 'TestStack', {
    adminToken: 'test-token-123456',
    finnhubApiKey: 'test-finnhub-key-1234',
  });
  const template = Template.fromStack(stack);

  test('creates Python 3.12 Lambda with the handler module and env vars', () => {
    template.hasResourceProperties('AWS::Lambda::Function', {
      FunctionName: 'stock-portfolio-lambda',
      Runtime: 'python3.12',
      Handler: 'stock_portfolio.lambda_handler',
      Environment: {
        Variables: {
          ADMIN_TOKEN: 'test-token-123456',
          FINNHUB_API_KEY: 'test-finnhub-key-1234',
          HOLDINGS_TABLE_NAME: { Ref: Object.keys(template.findResources('AWS::DynamoDB::Table'))[0] },
        },
      },
    });
  });

  test('creates a retained DynamoDB holdings table keyed by symbol', () => {
    template.hasResource('AWS::DynamoDB::Table', {
      DeletionPolicy: 'Retain',
      Properties: {
        TableName: 'stock-portfolio-holdings',
        KeySchema: [{ AttributeName: 'symbol', KeyType: 'HASH' }],
      },
    });
  });

  test('exposes a public function URL', () => {
    template.hasResourceProperties('AWS::Lambda::Url', { AuthType: 'NONE' });
  });

  test('rejects a missing or short admin token', () => {
    const key = 'test-finnhub-key-1234';
    expect(() => new StockPortfolioStack(new cdk.App(), 'A', { adminToken: '', finnhubApiKey: key })).toThrow(/adminToken/);
    expect(() => new StockPortfolioStack(new cdk.App(), 'B', { adminToken: 'short', finnhubApiKey: key })).toThrow(/adminToken/);
  });

  test('rejects a missing Finnhub API key', () => {
    expect(() => new StockPortfolioStack(new cdk.App(), 'C', { adminToken: 'test-token-123456', finnhubApiKey: '' })).toThrow(/finnhubApiKey/);
  });
});

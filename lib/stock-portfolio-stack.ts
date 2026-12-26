import * as cdk from 'aws-cdk-lib';
import { Construct } from 'constructs';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as path from 'path';

export interface StockPortfolioStackProps extends cdk.StackProps {
  /** Secret required (header x-admin-token) to add or remove holdings. */
  adminToken: string;
  /** Free Finnhub API key (https://finnhub.io) used to fetch live stock prices. */
  finnhubApiKey: string;
}

export class StockPortfolioStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props: StockPortfolioStackProps) {
    super(scope, id, props);

    if (!props.adminToken || props.adminToken.length < 12) {
      throw new Error(
        'adminToken is required (min 12 chars). Deploy with: ' +
          'npx cdk deploy stock-portfolio-stack -c adminToken=<your-secret>',
      );
    }

    if (!props.finnhubApiKey || props.finnhubApiKey.length < 10) {
      throw new Error(
        'finnhubApiKey is required (free key from https://finnhub.io). Deploy with: ' +
          'npx cdk deploy stock-portfolio-stack -c adminToken=<your-secret> -c finnhubApiKey=<your-key>',
      );
    }

    // One row per stock symbol. Retained on stack deletion to protect your data.
    const holdingsTable = new dynamodb.Table(this, 'HoldingsTable', {
      tableName: 'stock-portfolio-holdings',
      partitionKey: { name: 'symbol', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: cdk.RemovalPolicy.RETAIN,
    });

    // All logic lives in lambdas/stock_portfolio.py (and dashboard.html).
    const portfolioLambda = new lambda.Function(this, 'StockPortfolioLambda', {
      functionName: 'stock-portfolio-lambda',
      runtime: lambda.Runtime.PYTHON_3_12,
      handler: 'stock_portfolio.lambda_handler',
      code: lambda.Code.fromAsset(path.join(__dirname, '..', 'lambdas')),
      timeout: cdk.Duration.seconds(20),
      memorySize: 256,
      logGroup: new logs.LogGroup(this, 'StockPortfolioLogGroup', {
        retention: logs.RetentionDays.ONE_MONTH,
        removalPolicy: cdk.RemovalPolicy.DESTROY,
      }),
      environment: {
        HOLDINGS_TABLE_NAME: holdingsTable.tableName,
        ADMIN_TOKEN: props.adminToken,
        FINNHUB_API_KEY: props.finnhubApiKey,
      },
    });

    holdingsTable.grantReadWriteData(portfolioLambda);

    // Public HTTPS endpoint:
    //   GET /  GET /api/portfolio            -> public view
    //   POST /api/holdings, DELETE /api/holdings/{SYMBOL}, GET /api/session -> need x-admin-token
    const fnUrl = portfolioLambda.addFunctionUrl({
      authType: lambda.FunctionUrlAuthType.NONE,
    });

    new cdk.CfnOutput(this, 'PortfolioUrl', {
      value: fnUrl.url,
      description: 'Open this URL in a browser to view your stock portfolio website',
    });
  }
}

import {
  AgentSupervisorIntegration,
  AllotmentTableReferenceProps
} from '@ps-ds/pbagentutils';
import { Api } from '@ps-refarch/bff-api';
import { FeatureFlags } from '@ps-refarch/feature-flag';
import { Duration, RemovalPolicy, Stack } from 'aws-cdk-lib';
import { AttributeType, BillingMode, Table } from 'aws-cdk-lib/aws-dynamodb';
import { SecurityGroup, SubnetType, Vpc } from 'aws-cdk-lib/aws-ec2';
import { ServicePrincipal } from 'aws-cdk-lib/aws-iam';
import {
  DockerImageCode,
  DockerImageFunction,
  Tracing
} from 'aws-cdk-lib/aws-lambda';
import { Secret } from 'aws-cdk-lib/aws-secretsmanager';
import { StringParameter } from 'aws-cdk-lib/aws-ssm';
import {
  DefinitionBody,
  // Parallel,
  StateMachine
} from 'aws-cdk-lib/aws-stepfunctions';
import { LambdaInvoke } from 'aws-cdk-lib/aws-stepfunctions-tasks';
import { MonitoringFacade } from 'cdk-monitoring-constructs';
import { Construct } from 'constructs';
import { join } from 'path';
import {
  getLambdaAlarmConfigValues,
  getStepFunctionAlarmConfig
} from './monitoring/monitor-alarms';
/* eslint-disable no-new */

export interface AsyncApiProps {
  envName: string;
  namespace: string;
  isFeatureBranch: boolean;
  isProduction: boolean;
  flags: FeatureFlags;
  handlerDuration?: Duration;
  monitoringFacade?: MonitoringFacade;
  completionType: string;
  namePrefix: string;
  region: string;
  account: string;
  vpcId?: string;
  ecrRepo: string;
  securityGroupId: string;
  sessionTableAccount: string;
  sharedServiceEnv: string;
  modelDeploymentName: string;
  allotmentConfig?: AllotmentTableReferenceProps;
}

export class AsyncApi extends Construct {
  public api: Api;

  public constructor(scope: Stack, id: string, props: AsyncApiProps) {
    super(scope, id);

    const {
      envName,
      namespace,
      monitoringFacade,
      namePrefix,
      completionType,
      allotmentConfig
    } = props;
    const handlerDuration = props.handlerDuration || Duration.minutes(15);

    const alarmPrefix = namePrefix;

    // aws secretsmanager create-secret --name openai/dev --secret-string "{\"key\":\"sk-<api-key>\"}"
    // aws secretsmanager get-secret-value --secret-id openai/dev
    const openAISecret = Secret.fromSecretNameV2(
      this,
      'OpenAI secret',
      `psds-${namespace}-azureopenai`
    );

    const sfSecret = Secret.fromSecretNameV2(
      this,
      'Snowflake CI secret',
      `psds-${namespace}-ci`
    );

    const supervisor = new AgentSupervisorIntegration(
      this,
      'supervisor integration',
      {
        namespace,
        envName,
        completionType,
        allotmentConfig
      }
    );

    const trackingTable = new Table(this, 'pbfda tracking table', {
      tableName: `${namePrefix}-tracking-table`,
      partitionKey: { name: 'id', type: AttributeType.STRING },
      sortKey: { name: 'sortKey', type: AttributeType.NUMBER },
      billingMode: BillingMode.PAY_PER_REQUEST,
      pointInTimeRecovery: true,
      ...(props.isFeatureBranch
        ? { removalPolicy: RemovalPolicy.DESTROY }
        : { removalPolicy: RemovalPolicy.RETAIN, deletionProtection: true }),
      ...(supervisor.trackingTableOptions || {})
    });

    const stagingTable = new Table(this, 'pbfda staging table', {
      tableName: `${namePrefix}-staging-table`,
      partitionKey: { name: 'id', type: AttributeType.STRING },
      sortKey: { name: 'sortKey', type: AttributeType.NUMBER },
      billingMode: BillingMode.PAY_PER_REQUEST,
      // pointInTimeRecovery: true,
      timeToLiveAttribute: 'expireAt',
      ...(props.isFeatureBranch
        ? { removalPolicy: RemovalPolicy.DESTROY }
        : { removalPolicy: RemovalPolicy.RETAIN, deletionProtection: true }),
      ...(supervisor.trackingTableOptions || {})
    });

    supervisor.connectToEventBus({ trackingTable });

    // if (props.isFeatureBranch) {
    //   trackingTable.applyRemovalPolicy(RemovalPolicy.DESTROY);
    //   stagingTable.applyRemovalPolicy(RemovalPolicy.DESTROY);
    // }
    if (monitoringFacade) {
      monitoringFacade.monitorDynamoTable({
        table: trackingTable,
        alarmFriendlyName: `${alarmPrefix}-tracking-table`,
        humanReadableName: `pbfda Request Tracking Table`
      });

      monitoringFacade.monitorDynamoTable({
        table: stagingTable,
        alarmFriendlyName: `${alarmPrefix}-staging-table`,
        humanReadableName: `pbfda staging Table`
      });
    }

    const commonLambdaEnvironment = {
      PS_NAMESPACE: props.namespace,
      PS_ENVIRONMENT: props.envName,
      PS_METRICS_NAMESPACE: alarmPrefix,
      PS_TRACKING_TABLE: trackingTable.tableName,
      PS_STAGING_TABLE: stagingTable.tableName,
      PS_MODEL_DEPLOYMENT_NAME: props.modelDeploymentName,
      ...props.flags.lambdaVars,
      ...supervisor.lambdaVars
    };

    const vpc = Vpc.fromLookup(this, 'pbfda Environment VPC lookup', {
      vpcId: props.vpcId
    });

    const securityGroup = SecurityGroup.fromSecurityGroupId(
      this,
      'SG',
      props.securityGroupId,
      {
        mutable: false
      }
    );

    const requestHandler = new DockerImageFunction(
      this,
      'pbfda request handler',
      {
        code: DockerImageCode.fromImageAsset(
          join(__dirname, '../../../functions/request_handler')
        ),
        timeout: handlerDuration,
        memorySize: 5120,
        tracing: Tracing.ACTIVE,
        securityGroups: [securityGroup],
        vpcSubnets: { subnetType: SubnetType.PRIVATE_WITH_EGRESS },
        vpc,
        environment: {
          ...commonLambdaEnvironment,
          PS_OPENAI_SECRET: openAISecret.secretName,
          PS_CI_SECRET: sfSecret.secretName
        }
      }
    );
    ((fn) => {
      openAISecret.grantRead(fn);
      sfSecret.grantRead(fn);
      trackingTable.grantReadWriteData(fn);
      supervisor.grantPermissions(fn);
    })(requestHandler);

    // const ragDataHandler = new DockerImageFunction(this, 'RAG Data handler', {
    //   code: DockerImageCode.fromImageAsset(
    //     join(__dirname, '../../../functions/rag_handler')
    //   ),
    //   timeout: handlerDuration,
    //   memorySize: 5120,
    //   tracing: Tracing.ACTIVE,
    //   securityGroups: [securityGroup],
    //   vpcSubnets: { subnetType: SubnetType.PRIVATE_WITH_EGRESS },
    //   vpc,
    //   environment: {
    //     ...commonLambdaEnvironment,
    //     PS_OPENAI_SECRET: openAISecret.secretName,
    //     PS_CI_SECRET: sfSecret.secretName
    //   }
    // });
    // ((fn) => {
    //   openAISecret.grantRead(fn);
    //   sfSecret.grantRead(fn);
    //   trackingTable.grantReadWriteData(fn);
    //   supervisor.grantPermissions(fn);
    // })(ragDataHandler);

    // const nonRagDataHandler = new DockerImageFunction(
    //   this,
    //   'Non RAG Data handler',
    //   {
    //     code: DockerImageCode.fromImageAsset(
    //       join(__dirname, '../../../functions/non_rag_handler')
    //     ),
    //     timeout: handlerDuration,
    //     memorySize: 5120,
    //     tracing: Tracing.ACTIVE,
    //     securityGroups: [securityGroup],
    //     vpcSubnets: { subnetType: SubnetType.PRIVATE_WITH_EGRESS },
    //     vpc,
    //     environment: {
    //       ...commonLambdaEnvironment,
    //       PS_OPENAI_SECRET: openAISecret.secretName,
    //       PS_CI_SECRET: sfSecret.secretName
    //     }
    //   }
    // );
    // ((fn) => {
    //   openAISecret.grantRead(fn);
    //   sfSecret.grantRead(fn);
    //   trackingTable.grantReadWriteData(fn);
    //   stagingTable.grantReadWriteData(fn);
    //   supervisor.grantPermissions(fn);
    // })(nonRagDataHandler);

    const responseGenerationHandler = new DockerImageFunction(
      this,
      'Response Generation Handler',
      {
        code: DockerImageCode.fromImageAsset(
          join(__dirname, '../../../functions/response_generation_handler')
        ),
        timeout: handlerDuration,
        memorySize: 5120,
        tracing: Tracing.ACTIVE,
        securityGroups: [securityGroup],
        vpcSubnets: { subnetType: SubnetType.PRIVATE_WITH_EGRESS },
        vpc,
        environment: {
          ...commonLambdaEnvironment,
          PS_OPENAI_SECRET: openAISecret.secretName,
          PS_CI_SECRET: sfSecret.secretName
        }
      }
    );
    ((fn) => {
      openAISecret.grantRead(fn);
      sfSecret.grantRead(fn);
      trackingTable.grantReadWriteData(fn);
      stagingTable.grantReadWriteData(fn);
      supervisor.grantPermissions(fn);
    })(responseGenerationHandler);

    const writeResultHandler = new DockerImageFunction(
      this,
      'pbfda Write Result Handler',
      {
        code: DockerImageCode.fromImageAsset(
          join(__dirname, '../../../functions/write_result_handler')
        ),
        timeout: handlerDuration,
        memorySize: 1024,
        tracing: Tracing.ACTIVE,
        environment: {
          ...commonLambdaEnvironment,
          PS_OPENAI_SECRET: openAISecret.secretName
        }
      }
    );
    openAISecret.grantRead(writeResultHandler);
    trackingTable.grantReadWriteData(writeResultHandler);

    // Monitor all Step Function lambdas and set up alerting. Note that you can add two optional
    // values:
    // - baseLatencyThreshold: the base latency threshold for the lambda, we calculate alarms based on this
    //   for the p50, p90, and p99 levels
    // - maxLatency: the maximum latency for the lambda, this is only used if you want an alarm any time
    //   the latency exceeds this value
    if (monitoringFacade) {
      [
        {
          fn: requestHandler,
          name: 'pbfda Request Handler',
          alarms: true,
          baseLatencyThreshold: 30000,
          maxLatency: 50000
        },
        // {
        //   fn: ragDataHandler,
        //   name: 'RAG Data Handler',
        //   alarms: true,
        //   baseLatencyThreshold: 30000,
        //   maxLatency: 50000
        // },
        // {
        //   fn: nonRagDataHandler,
        //   name: 'Non RAG Data Handler',
        //   alarms: true,
        //   baseLatencyThreshold: 30000,
        //   maxLatency: 50000
        // },
        {
          fn: responseGenerationHandler,
          name: 'Response Generation Handler',
          alarms: true,
          baseLatencyThreshold: 30000,
          maxLatency: 50000
        },
        {
          fn: writeResultHandler,
          name: 'pbfda Write Result Handler',
          alarms: false
        }
      ].forEach(
        ({
          fn: lambdaFunction,
          name: humanReadableName,
          alarms,
          ...options
        }) => {
          monitoringFacade.monitorLambdaFunction({
            lambdaFunction,
            alarmFriendlyName: `${namePrefix}-${humanReadableName
              .toLowerCase()
              .replace(' ', '-')}`,
            humanReadableName,
            ...(alarms
              ? getLambdaAlarmConfigValues({
                  fn: lambdaFunction,
                  namespace,
                  baseLatencyThreshold: options.baseLatencyThreshold,
                  maxLatency: options.maxLatency
                })
              : {})
          });
        }
      );
    }

    const handleRequestState = new LambdaInvoke(
      this,
      'Interpret User Question',
      {
        lambdaFunction: requestHandler
      }
    );
    // const getRagDataState = new LambdaInvoke(this, 'Get Data from RAG', {
    //   lambdaFunction: ragDataHandler
    // });
    // const getNonRagDataState = new LambdaInvoke(this, 'Get Data from Non-RAG', {
    //   lambdaFunction: nonRagDataHandler
    // });
    const generateResponseState = new LambdaInvoke(
      this,
      'Generate OpenAI response',
      {
        lambdaFunction: responseGenerationHandler
      }
    );
    const writeResultState = new LambdaInvoke(this, 'pbfda Write result', {
      lambdaFunction: writeResultHandler
    });

    // Create Parallel step to get Rag & non-RAG data in parallel:
    // const parallelSteps = new Parallel(this, 'Get RAG & Non-RAG Data');
    // parallelSteps.branch(getNonRagDataState);
    // parallelSteps.branch(getRagDataState);

    const preStep = supervisor.getPreStep(this);
    const postStep = supervisor.getPostStep(this);

    const steps = preStep
      .next(handleRequestState)
      // .next(parallelSteps)
      .next(generateResponseState)
      .next(writeResultState)
      .next(postStep);

    const sf = new StateMachine(this, 'pbfda OpenAI Completion Machine', {
      definitionBody: DefinitionBody.fromChainable(
        supervisor.wrapDefinition(steps)
      ),
      tracingEnabled: true
    });
    if (monitoringFacade) {
      monitoringFacade.monitorStepFunction({
        stateMachine: sf,
        alarmFriendlyName: `${alarmPrefix}-OpenAI-Completion-Machine`,
        humanReadableName: `pbfda OpenAI Completion Machine`,
        addToDetailDashboard: true,
        addToSummaryDashboard: true,
        ...getStepFunctionAlarmConfig({
          isProduction: props.isProduction,
          namespace
        })
      });
    }

    ((stepFunction) => {
      stepFunction.grantStartExecution(
        new ServicePrincipal('events.amazonaws.com')
      );
    })(sf);

    supervisor.invokeStateMachine({ sf });

    new StringParameter(this, 'pbfda Tracking table name', {
      parameterName: `/${scope.stackName}/trackingTableName`,
      stringValue: trackingTable.tableName
    });
  }
}

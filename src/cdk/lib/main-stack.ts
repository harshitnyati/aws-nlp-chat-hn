import { cleanName, getNamespace } from '@ps-refarch/cdk-utils';
import { FeatureFlags } from '@ps-refarch/feature-flag';
import { CoreStack } from '@ps-refarch/serverless-constructs';
import {
  MonitoringFacade,
  SnsAlarmActionStrategy
} from 'cdk-monitoring-constructs';

import { Construct } from 'constructs';
// import { join } from 'path';

// import { FeatureFlags } from '@ps-refarch/feature-flag';
import { AlertNotifier } from '@ps-refarch/alert-notifications';
import { Duration } from 'aws-cdk-lib';
import { Topic } from 'aws-cdk-lib/aws-sns';
import { AsyncApi } from './components/async-api';
import { MainStackProps } from './main-stack-props';

/* eslint-disable no-new */

/**
 * The completion type for the agent. This is EXTREMELY important and must be
 * set for your agent's completion type.
 */
// export const COMPLETION_TYPE = 'pbfda-chatbot';

export class MainStack extends CoreStack {
  public constructor(
    scope: Construct,
    id: string,
    appStackProps: MainStackProps
    // commitId?: string
  ) {
    if (appStackProps.env == null) {
      throw new Error('must pass fixed environment');
    }
    // console.log(commitId);
    const { acctEnvProps, packageName, prefix } = appStackProps;
    const { isProduction, modelDeploymentName } = acctEnvProps;
    const { envName } = appStackProps;
    const namespace = getNamespace(envName);
    const { region, account } = acctEnvProps.env;
    const isFeatureBranch = !isProduction && envName !== namespace;
    const isDev = namespace === 'dev';

    super(scope, id, {
      ...appStackProps,
      isFeatureBranch
      // By default feature branch stacks self-destruct in 7 days. You can override this.
      // selfDestruct: false,
      // selfDestruct: Duration.minutes(15)
    });

    const namePrefix = `${prefix}-${packageName}-${cleanName(envName, true)}`;

    // Need to specify the session table account right now. Like to fix this in the
    // future.
    if (acctEnvProps.sessionTable?.account == null) {
      throw new Error(
        `account-env.json must specify sessionTable.account for environment ${envName}`
      );
    }

    // Need to specify the shared services environment.
    if (acctEnvProps.sharedServiceEnv == null) {
      throw new Error(
        `account-env.json must specify sharedServiceEnv for environment ${envName}`
      );
    }

    const flags = new FeatureFlags(this, 'feature flags', {
      namespace,
      envName,
      defaultLambdaVars: appStackProps.lambdaVars
    });

    // It seems to be standard for MFEs not to alarm in dev, so we'll follow suit.
    let monitoringFacade: MonitoringFacade | undefined;
    if (!isDev || process.env.MONITORING_ENABLED === 'true') {
      const onAlarmTopic = new Topic(this, `alert-topic-${namespace}`, {
        topicName: `${namePrefix}-alerts`
      });

      new AlertNotifier(this, `${packageName} Alert Notifications`, {
        namespace,
        region,
        enableSlack: true,
        topic: onAlarmTopic,
        forceDeploy: true
      });

      monitoringFacade = new MonitoringFacade(this, `${namePrefix}-Monitor`, {
        // Defaults are provided for these, but they can be customized as desired
        metricFactoryDefaults: {
          period: Duration.minutes(5)
        },
        alarmFactoryDefaults: {
          alarmNamePrefix: namePrefix,
          ...(onAlarmTopic
            ? {
                actionsEnabled: true,
                datapointsToAlarm: 3,
                evaluationPeriods: 5,
                action: new SnsAlarmActionStrategy({
                  onAlarmTopic
                })
              }
            : {
                actionsEnabled: false
              })
        }
      });
    }

    new AsyncApi(this, 'Async API', {
      envName,
      namespace,
      namePrefix,
      monitoringFacade,
      isFeatureBranch,
      isProduction,
      region,
      account,
      completionType: packageName,
      flags,
      handlerDuration: Duration.minutes(5),
      vpcId: acctEnvProps.vpcId,
      securityGroupId: acctEnvProps.securityGroupId,
      ecrRepo: acctEnvProps.ecrRepo,
      modelDeploymentName,
      sharedServiceEnv: acctEnvProps.sharedServiceEnv,
      sessionTableAccount: acctEnvProps.sessionTable.account,
      allotmentConfig: acctEnvProps.allotmentConfig
    });
  }
}

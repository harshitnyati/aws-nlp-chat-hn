import {
  APIGatewayAlarmConfig,
  LambdaFunctionAlarmConfig,
  LocalFunctionRef
} from '@ps-refarch/bff-api';
import { Duration } from 'aws-cdk-lib';
import { RestApiBase } from 'aws-cdk-lib/aws-apigateway';
import { ITable } from 'aws-cdk-lib/aws-dynamodb';
import { IFunction } from 'aws-cdk-lib/aws-lambda';
import { StateMachine } from 'aws-cdk-lib/aws-stepfunctions';
import {
  ApiGatewayMonitoringProps,
  DynamoTableMonitoringProps,
  StepFunctionMonitoringProps
} from 'cdk-monitoring-constructs';

function isQA(namespace: string) {
  return namespace === 'qa' || namespace === 'dev';
}

const minMetricSamplesToAlarm = undefined;

export function getGatewayAlarmConfig(props: {
  namespace: string;
  isProduction: boolean;
  prefix: string;
}): APIGatewayAlarmConfig {
  const { namespace, isProduction, prefix } = props;

  if (isProduction || isQA(namespace)) {
    return {
      // the 5XX error is an error we will check on for Pager Duty, having a 10% warning and a 35% critical (warning and critical are only two options)
      add5XXFaultRateAlarm: {
        Warning: {
          alarmDescriptionOverride: '5XX Error rate too high.',
          maxErrorRate: 0.1,
          minMetricSamplesToAlarm
        },
        // This alert will be present in slack, but will also trigger a pager duty incident, b/c of the name beginning with pd
        Critical: {
          alarmNameOverride: isProduction
            ? `pd-${prefix}-APIGatewayError-5XXFault-Rate-Critical`
            : `${namespace}-${prefix}-APIGatewayError-5XXFault-Rate-Critical`,
          alarmDescriptionOverride: '5XX Error rate critical.',
          maxErrorRate: 0.35,
          minMetricSamplesToAlarm
        }
      }
    };
  }

  return {};
}

export function GatewayAlarms(props: {
  namespace: string;
  isProduction: boolean;
  api: RestApiBase;
  prefix: string;
}): ApiGatewayMonitoringProps {
  const { namespace, isProduction, api, prefix } = props;

  const alarmName = `APIGatewayAlarm-${api.restApiName}`;
  const alarmPrettyName = `${api.restApiName}`;

  return {
    api,
    alarmFriendlyName: alarmName,
    humanReadableName: alarmPrettyName,
    ...getGatewayAlarmConfig({
      namespace,
      isProduction,
      prefix
    })
  };
}

/**
 * Get the lambda alarm config.
 * @param props
 * @returns
 */
export function getLambdaAlarmConfigValues(props: {
  fn: IFunction;
  namespace: string;
  baseLatencyThreshold?: number;
  maxLatency?: number;
}): LambdaFunctionAlarmConfig {
  const {
    namespace,
    baseLatencyThreshold: _baseLatencyThreshold,
    maxLatency
  } = props;
  const isProduction = namespace.startsWith('prod');
  const baseLatencyThreshold = _baseLatencyThreshold ?? 1000;

  if (isQA(namespace)) {
    return {
      ...(maxLatency
        ? {
            addMaxLatencyAlarm: {
              Critical: {
                maxLatency: Duration.millis(maxLatency),
                datapointsToAlarm: 1,
                evaluationPeriods: 1,
                minMetricSamplesToAlarm
              }
            }
          }
        : {}),
      addFaultRateAlarm: {
        Critical: {
          maxErrorRate: 0.1,
          minMetricSamplesToAlarm
        }
      },
      addConcurrentExecutionsCountAlarm: {
        Critical: {
          maxRunningTasks: 50,
          minMetricSamplesToAlarm
        }
      },
      addEnhancedMonitoringMaxMemoryUtilizationAlarm: {
        Critical: {
          maxUsagePercent: 50,
          minMetricSamplesToAlarm
        }
      },
      addLatencyP50Alarm: {
        Critical: {
          maxLatency: Duration.millis(baseLatencyThreshold * 0.8),
          minMetricSamplesToAlarm,
          evaluateLowSampleCountPercentile: false
        }
      },
      addLatencyP90Alarm: {
        Critical: {
          maxLatency: Duration.millis(baseLatencyThreshold * 4),
          minMetricSamplesToAlarm,
          evaluateLowSampleCountPercentile: false
        }
      },
      addLatencyP99Alarm: {
        Critical: {
          maxLatency: Duration.millis(baseLatencyThreshold * 8),
          minMetricSamplesToAlarm,
          evaluateLowSampleCountPercentile: false
        }
      }
    };
  }

  if (isProduction) {
    return {
      addFaultRateAlarm: {
        Critical: {
          maxErrorRate: 0.1,
          minMetricSamplesToAlarm
        }
      },
      addConcurrentExecutionsCountAlarm: {
        Critical: {
          maxRunningTasks: 50,
          minMetricSamplesToAlarm
        }
      },
      addEnhancedMonitoringMaxMemoryUtilizationAlarm: {
        Critical: {
          maxUsagePercent: 50,
          minMetricSamplesToAlarm
        }
      },
      addLatencyP50Alarm: {
        Critical: {
          maxLatency: Duration.millis(baseLatencyThreshold * 0.8),
          minMetricSamplesToAlarm,
          evaluateLowSampleCountPercentile: false
        }
      },
      addLatencyP90Alarm: {
        Critical: {
          maxLatency: Duration.millis(baseLatencyThreshold * 4),
          minMetricSamplesToAlarm,
          evaluateLowSampleCountPercentile: false
        }
      },
      addLatencyP99Alarm: {
        Critical: {
          maxLatency: Duration.millis(baseLatencyThreshold * 8),
          minMetricSamplesToAlarm,
          evaluateLowSampleCountPercentile: false
        }
      }
    };
  }

  return {};
}

/**
 * Get the lambda alarm config. This is designed to be used with the BFFApi construct.
 * Internally it calls getLambdaAlarmConfigValues and uses the baseLatencyThreshold from
 * the ref.
 * @param props
 * @returns alarm config
 */
export function getLambdaAlarmConfig(props: {
  ref: LocalFunctionRef;
  fn: IFunction;
  namespace: string;
  method: string;
  uriPath: string;
  methodPath: string;
}): LambdaFunctionAlarmConfig {
  const { fn, ref, namespace } = props;
  return getLambdaAlarmConfigValues({
    fn,
    namespace,
    baseLatencyThreshold: ref?.alarmLatencyThreshold
  });
}

export function DynamoDbAlarms(
  envName: string,
  namespace: string,
  isProduction: boolean,
  table: ITable,
  tableName: string
): DynamoTableMonitoringProps {
  const alarmName = `TableAlarm-${tableName}`;
  const alarmPrettyName = `${tableName}`;

  if (isQA(namespace)) {
    return {
      table,
      alarmFriendlyName: alarmName,
      humanReadableName: alarmPrettyName,
      addSystemErrorCountAlarm: {
        Critical: {
          // TBD: Maybe we should allow some noise here?  Do we want a production alert if DDB 500s and then recovers?
          maxErrorCount: 1,
          minMetricSamplesToAlarm
        }
      },
      addReadThrottledEventsCountAlarm: {
        Critical: {
          maxThrottledEventsThreshold: 5,
          minMetricSamplesToAlarm
        }
      },
      addWriteThrottledEventsCountAlarm: {
        Critical: {
          maxThrottledEventsThreshold: 5,
          minMetricSamplesToAlarm
        }
      }
    };
  }

  if (isProduction) {
    return {
      table,
      alarmFriendlyName: alarmName,
      humanReadableName: alarmPrettyName,
      addSystemErrorCountAlarm: {
        Critical: {
          // TBD: Maybe we should allow some noise here?  Do we want a production alert if DDB 500s and then recovers?
          maxErrorCount: 1,
          minMetricSamplesToAlarm
        }
      },
      addReadThrottledEventsCountAlarm: {
        Critical: {
          maxThrottledEventsThreshold: 5,
          minMetricSamplesToAlarm
        }
      },
      addWriteThrottledEventsCountAlarm: {
        Critical: {
          maxThrottledEventsThreshold: 5,
          minMetricSamplesToAlarm
        }
      }
    };
  }

  return {
    table,
    alarmFriendlyName: alarmName,
    humanReadableName: alarmPrettyName
  };
}

export function getStepFunctionAlarmConfig(props: {
  namespace: string;
  isProduction: boolean;
}) {
  const { namespace, isProduction } = props;
  if (isQA(namespace)) {
    return {
      addTimedOutExecutionCountAlarm: {
        Critical: {
          maxErrorCount: 1,
          datapointsToAlarm: 1,
          evaluationPeriods: 1,
          minMetricSamplesToAlarm
        }
      },
      addFailedExecutionCountAlarm: {
        Critical: {
          maxErrorCount: 4,
          datapointsToAlarm: 1,
          evaluationPeriods: 1,
          minMetricSamplesToAlarm
        }
      },
      addFailedExecutionRateAlarm: {
        Critical: {
          maxErrorRate: 0.5,
          minMetricSamplesToAlarm
        }
      },
      addThrottledExecutionCountAlarm: {
        Critical: {
          maxErrorCount: 1,
          datapointsToAlarm: 1,
          evaluationPeriods: 1,
          minMetricSamplesToAlarm
        }
      }
    };
  }

  if (isProduction) {
    return {
      addTimedOutExecutionCountAlarm: {
        Critical: {
          maxErrorCount: 1,
          datapointsToAlarm: 1,
          evaluationPeriods: 1
        }
      },
      addFailedExecutionRateAlarm: {
        Critical: {
          maxErrorRate: 0.1,
          datapointsToAlarm: 1,
          evaluationPeriods: 1
        }
      },
      addThrottledExecutionCountAlarm: {
        Critical: {
          maxErrorCount: 1,
          datapointsToAlarm: 1,
          evaluationPeriods: 1
        }
      }
    };
  }

  return {};
}

export function StepFunctionAlarms(
  namespace: string,
  isProduction: boolean,
  machine: StateMachine,
  machineName: string
): StepFunctionMonitoringProps {
  const alarmName = `StepFunctionAlarm-${machineName}`;
  const alarmPrettyName = `${machineName}`;

  const alarmConfig = getStepFunctionAlarmConfig({
    isProduction,
    namespace
  });

  return {
    stateMachine: machine,
    alarmFriendlyName: alarmName,
    humanReadableName: alarmPrettyName,
    ...alarmConfig
  };
}

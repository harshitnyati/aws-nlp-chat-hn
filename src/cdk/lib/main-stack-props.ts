import { StackProps } from 'aws-cdk-lib';
import { AllotmentTableReferenceProps } from '@ps-ds/pbagentutils';

interface BaseAccountEnvProps {
  /**
   * AWS account environment info.
   */
  env: {
    /**
     * The AWS account.
     */
    account: string;
    /**
     * The region. Normally pre-prod are all deployed into the same region.
     */
    region: string;
  };

  sharedServiceEnv: string;
  caching?: boolean;
  isProduction: boolean;
  sessionTable?: {
    account: string;
  };
}

export interface DSAgentAccountEnvProps extends BaseAccountEnvProps {
  // prefix: string;
  notificationEmail: string;
  tagEnv: string;
  instanceSize: string;
  instanceMemory: number;
  vpcId: string;
  securityGroupId: string;
  ecrRepo: string;
  modelDeploymentName: string;
  allotmentConfig?: AllotmentTableReferenceProps;
}

export interface MainStackProps extends StackProps {
  /**
   * Package name from package.json.
   */
  packageName: string;

  /**
   * The environment name. This is either something like `dev`, `qa`, `prod`, etc. for
   * fixed deployed environments, or `dev/your-feature-branch-name` for feature branch
   * deployments.
   */
  envName: string;

  /**
   * Prefix name for stack and resources
   */
  prefix: string;

  /**
   * The basic account environment. Taken from account-env.json.
   */
  acctEnvProps: DSAgentAccountEnvProps;

  /**
   * Set of environment variables to be passed to all lambdas. Optional.
   */
  lambdaVars?: {
    [key: string]: string;
  };
}

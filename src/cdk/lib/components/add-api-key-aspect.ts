import { IAspect } from 'aws-cdk-lib';
import { CfnMethod, MethodOptions } from 'aws-cdk-lib/aws-apigateway';
import { IConstruct } from 'constructs';

/* eslint-disable no-param-reassign */
export class AddApiKeyAspect implements IAspect {
  readonly methodOptions: MethodOptions;

  public constructor(_methodOptions: MethodOptions) {
    this.methodOptions = _methodOptions;
  }

  public visit(node: IConstruct): void {
    if (node instanceof CfnMethod) {
      node.apiKeyRequired = this.methodOptions.apiKeyRequired;
      node.requestParameters = {
        ...(node.requestParameters || {}),
        ...this.methodOptions.requestParameters
      };
    }
  }
}

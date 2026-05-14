import { DynamoDBClient } from '@aws-sdk/client-dynamodb';
import { DynamoDBDocumentClient, GetCommand } from '@aws-sdk/lib-dynamodb';
import { Messages, TestType, generateStandardSession, getExecution, getExecutionStatus, getStateMachineArn, runIntegrationTestSuite } from '@ps-ds/pbagentutils';
import { cleanName, getBranch } from '@ps-refarch/cdk-utils';
import { join } from 'path';
import { runEngagementAllotmentTests, runEngagementQuotaTests } from './test-allotment-conditions';
import { SESSION_CONTENTS } from './test-session-contents';

// eslint-disable-next-line @typescript-eslint/no-var-requires
const { argv } = require('yargs/yargs')(process.argv.slice(2));
const testType = argv.testType as string | undefined;

const test_messages = [
  "Are there any payment options available for the Chromebook fee?"
];

const test_contents = argv.content ? [argv.content as string] : test_messages;

console.log(process.env.PS_ENVIRONMENT);

const docClient = DynamoDBDocumentClient.from(
  new DynamoDBClient({
    region: 'us-east-1'
  }));

export async function getChatbotStackName(envName?: string): Promise<string> {
  envName = envName || process.env.PS_ENVIRONMENT || cleanName(await getBranch());
  return `nsds-engagement-chatbot-${envName.replace(/\//g, '--')}-stack`;
}

async function runNSDS3675Test(): Promise<void> {
  const {xSessionRef} = await generateStandardSession({
    rootDir: join(__dirname, '..'),
    sessionRecord: SESSION_CONTENTS,
  });
  const sessionId = `test-nsds-3675-${Date.now()}`;
  const { statuses } = await runIntegrationTestSuite({
    name: "NSDS-3675",
    testType: TestType.AGENT,
    xSessionRef,
    sessionId,
    allowErrors: true,
    requestBodies: [{
      "completionType": "engagement-chatbot",
      "messages": [
        {
          "role": "user",
          "content": "Has PB_Student_08 attended SISCourse_PB01 course yesterday?"
        }
      ],
      "userProps": {
        "sisId": {
          "selectedStudent": "41262",
          "user": 622950,
          "students": [
            41355,
            41264,
            41271,
            42021,
            42032,
            42008,
            42097,
            42055
          ]
        },
        "firstName": "Gwendolyn",
        "lastName": "Acevedo",
        "persona": "parent"
      },
      "streaming": false,
      "language": "English"
    }],
    callback: ({ getCompletionResponse }) => {
      // const response = getCompletionResponse.response;
      // if (response.status !== 'completed') {
      //   throw new Error(`Career chatbot test did not return completed status but ${response.status}`);
      // }
      // const content = JSON.parse(response.content!) as Messages;
      // if (!content.some(c => c.role === 'assistant')) {
      //   throw new Error('No career chatbot response content found');
      // }
    }
  });

  if (statuses[0] !== 'responsegenerationfailed') {
    throw new Error('NSDS-3675 test did not fail as expected');
  }

  // The state machine should fail also
  const stateMachineArn = await getStateMachineArn(await getChatbotStackName());
  const stateMachineStatus = await getExecutionStatus(stateMachineArn, sessionId, 0);
  if (stateMachineStatus !== 'FAILED') {
    throw new Error('NSDS-3675 state machine did not fail as expected');
  }

  // Now let's check it failed with the right error
  const executionData = await getExecution(stateMachineArn, sessionId, 0);
  if (executionData.error !== "InvalidStudentException") {
    console.log('error in execution data:', executionData);
    throw new Error('NSDS-3675 state machine did not fail with InvalidStudentException');
  }

  if (JSON.parse(executionData.cause ?? '{}').errorMessage !== "'Test exception for NSDS-3675'") {
    console.log('error in execution data:', executionData);
    throw new Error('NSDS-3675 state machine did not fail with expected error message');
  }
}

async function runBasicTests(): Promise<void> {
  const {xSessionRef} = await generateStandardSession({
    rootDir: join(__dirname, '..'),
    sessionRecord: SESSION_CONTENTS,
  });
  await runIntegrationTestSuite({
    name: "basic-tests",
    testType: TestType.AGENT,
    xSessionRef,
    requestBodies: test_contents.map(content => ({
      completionType: "engagement-chatbot",
      messages: [
        {
          role: "user",
          content
        }
      ],
      streaming: true,
      userProps: {
        "sisId": {
          "selectedStudent": process.env.PS_ENVIRONMENT?.startsWith('dev') ? "4425" : process.env.PS_ENVIRONMENT?.startsWith('qa') ? "41264" : "28"
          //   "user": 622950,
          //   "students": [
          //     31963,
          //     18634,
          //     33831,
          //     37932,
          //     42609,
          //     20943,
          //     36357,
          //     29938,
          //     40904,
          //     15082,
          //     18380
          //   ]
        }
        // "persona": "parent"
      }
      //   "language": "English"
    })),
    callback: ({ getCompletionResponse }) => {
      const response = getCompletionResponse.response;
      if (response.status !== 'completed' && response.status !== 'summary_updated' && response.status !== 'contentfilterfailed') {
        throw new Error(`Career chatbot test did not return completed status but ${response.status}`);
      }
      const content = JSON.parse(response.content!) as Messages;
      if (!content.some(c => c.role === 'assistant')) {
        throw new Error('No career chatbot response content found');
      }
    }
  });
}

/**
 * Check DynamoDB for the summary record after the test has run
 */
async function checkDynamoDBForSummary(sessionId: string, lastSortKey: number): Promise<void> {
  const envName = process.env.PS_ENVIRONMENT ?? cleanName(await getBranch());
  const cleanEnvName = cleanName(envName, true);

  let foundOne = false;
  for (let i = 0; i <= lastSortKey; i++) {
    const params = {
      TableName: `nsds-engagement-chatbot-${cleanEnvName}-tracking-table`,
      Key: {
        id: sessionId,
        sortKey: i
      }
    };

    const result = await docClient.send(new GetCommand(params));
    console.log(`Checking DynamoDB record for sessionId: ${sessionId}, sortKey: ${i}`);
    if (result.Item && 
        result.Item.status !== 'summary_updated' && 
        typeof result.Item.summary === 'string') {
      console.log('Found matching DynamoDB record:', result.Item);
      foundOne = true; // Mark that we found at least one record
      return; // Exit after finding one matching record
    }
  }

  if (!foundOne) {
    // If no records were found in DynamoDB with the expected status and summary
    throw new Error('NSDS-4743 test failed: no summarized records found in DynamoDB tracking table.');
  }
}

async function testNSDS4743(): Promise<void> {
  const {xSessionRef} = await generateStandardSession({
    rootDir: join(__dirname, '..'),
    sessionRecord: SESSION_CONTENTS,
  });
  const sessionId = `test-nsds-4743-${Date.now()}`;
  
  // Parent-teacher style questions
  const parentQuestions = [
    "How is my child doing in mathematics class?",
    "Has there been any improvement in their reading comprehension?",
    "Is my child participating actively in class discussions?",
    "What areas does my child need to work on?",
    "How is their behavior in class?",
    "Are they completing their homework assignments on time?",
    "How are they getting along with their classmates?",
    "What was their performance on the recent science test?",
    "Do they seem engaged during history lessons?",
    "Should I be concerned about their writing skills?"
  ];

  let lastSortKey = 0;
  const response = await runIntegrationTestSuite({
    name: "NSDS-4743",
    testType: TestType.AGENT,
    xSessionRef,
    sessionId,
    requestBodies: parentQuestions.map(content => ({
      completionType: "engagement-chatbot",
      messages: [
        {
          role: "user",
          content
        }
      ],
      streaming: true,
      userProps: {
        "sisId": {
          "selectedStudent": process.env.PS_ENVIRONMENT?.startsWith('dev') ? "4425" : process.env.PS_ENVIRONMENT?.startsWith('qa') ? "41264" : "28"
        }
      }
    })),
    callback: async ({ getCompletionResponse }) => {
      const response = getCompletionResponse.response;
      if (response.status === 'summary_updated') {
        throw new Error(`NSDS-4743 test returned unexpected status: summary_updated`);
      }

      lastSortKey = getCompletionResponse.response.sortKey; // Capture the last sort key for summary check
    }
  });

  // DynamoDB record reading
  // Wait a few seconds for things to settle in DynamoDB
  await new Promise(resolve => setTimeout(resolve, 5000)); // Wait for 5 seconds to ensure records are in DynamoDB
  await checkDynamoDBForSummary(sessionId, lastSortKey);
}

(async () => {
  console.log('*** Running integration tests ***, testType:', testType);
  if (testType == null || testType === 'basic') {
    await runBasicTests();
  }

  // Only do allotment tests in dev, since that's the only place we can force failure
  if ((process.env.PS_ENVIRONMENT ?? 'dev').startsWith('dev')) {
    if (testType == null || testType === 'allotment') {
      await runEngagementAllotmentTests();
    }
    if (testType == null || testType === 'quota') {
      await runEngagementQuotaTests();
    }
    if (testType == null || testType === 'nsds-3675') {
      await runNSDS3675Test();
    }
    if (testType == null || testType === 'nsds-4743') {
      await testNSDS4743();
    }
  }

  if ((process.env.PS_ENVIRONMENT === 'dev/nsds-4743' && testType !== 'check-summary') || testType === 'nsds-4743') {
    // Always run this test in dev/nsds-4743 to ensure the summary working
    await testNSDS4743();
  }

  if (testType === 'check-summary' && argv.sessionId && argv.lastSortKey) {
    await checkDynamoDBForSummary(
      argv.sessionId as string,
      parseInt(`${argv.lastSortKey}`, 10)
    );
  }
  
  console.log('*** All tests passed (it may say failed above, but it did not) ***');
})();

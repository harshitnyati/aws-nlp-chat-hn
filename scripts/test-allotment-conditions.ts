import { generateStandardSession, getStateMachineArn, runAllotmentTests, runQuotaTests } from '@ps-ds/pbagentutils';
import { join } from 'path';
import { getChatbotStackName } from './test-integration';
import { SESSION_CONTENTS } from './test-session-contents';

// eslint-disable-next-line @typescript-eslint/no-var-requires
const { argv } = require('yargs/yargs')(process.argv.slice(2));
const sessionId = argv.sessionId ? `${argv.sessionId}` : `${Date.now()}`;

const test_contents = [
  "Is Adelphi University a 2 year or 4 year college?",
];

const requestBodies = test_contents.map(content => ({
  "completionType": "engagement-chatbot",
  "messages": [
      {
          "role": "user",
          "content": "Hi, I am Anna"
      }
  ],
  "streaming": true,
  "userProps": {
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
}));

export async function runEngagementAllotmentTests(): Promise<void> {
  const {xSessionRef} = await generateStandardSession({
    rootDir: join(__dirname, '..'),
    sessionRecord: SESSION_CONTENTS,
  });

  await runAllotmentTests({
    requestBodies,
    sessionId,
    stateMachineARN: await getStateMachineArn(await getChatbotStackName()),
    expectedGoodStatus: 'completed',
    xSessionRef,
  });
}

export async function runEngagementQuotaTests(): Promise<void> {
  const {xSessionRef} = await generateStandardSession({
    rootDir: join(__dirname, '..'),
    sessionRecord: SESSION_CONTENTS,
  });

  await runQuotaTests({
    requestBodies,
    sessionId,
    stateMachineArn: await getStateMachineArn(await getChatbotStackName()),
    xSessionRef,
  });
}
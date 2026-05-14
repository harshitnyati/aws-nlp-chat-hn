import {
  AccountEnvProps,
  cleanName,
  getAccountEnvPropsFilePath,
  getAccountEnvPropsForName,
  getAllAccountEnvProps,
  makeInstance
} from '@ps-refarch/cdk-utils';
import fs from 'fs';
import { join } from 'path';

const DEV_NAME = 'bogusdev';
const PREPROD_ACCOUNT = '234567890';
const PREPROD_REGION = 'aq-south-1';

const BOGUS_ACCOUNT_ENV_PROPS = {
  tooling: {
    names: ['bogus-tooling'],
    env: {
      account: '123456789',
      region: 'us-east-1'
    },
    isProduction: false
  },
  bogus: {
    names: [DEV_NAME, 'bogus-qa'],
    env: {
      account: PREPROD_ACCOUNT,
      region: PREPROD_REGION
    },
    isProduction: false
  },
  prod: {
    names: ['bogus-prod'],
    env: {
      account: '345678901',
      region: 'us-east-1'
    },
    isProduction: false
  }
};

describe('account-env.ts', () => {
  describe('cleanName', () => {
    test('cleans with remove slash', () => {
      const res = cleanName('dev/is-a-test?No!', true);
      expect(res).toBe('dev-is-a-test-no-');
    });
    test('cleans without remove slash', () => {
      const res = cleanName('dev/is-a-test?No!');
      expect(res).toBe('dev/is-a-test-no-');
    });
    test('cleans with defaults', () => {
      const res = cleanName();
      expect(res).toBe('unknown');
    });
  });

  describe('getAllAccountEnvProps', () => {
    // Stubs of external dependency functions for testing
    let existsSyncSpy: any;
    let readFileSyncSpy: any;

    // Actions to be done before each test
    beforeEach(() => {
      // Stub all external dependency functions of module to be tested
      existsSyncSpy = jest.spyOn(fs, 'existsSync');
      readFileSyncSpy = jest.spyOn(fs, 'readFileSync');
    });

    // Actions to be done after each test
    afterEach(() => {
      // Restore the stubs
      existsSyncSpy.mockRestore();
      readFileSyncSpy.mockRestore();
    });

    test('Scenario 1: No local account env props file exists', async () => {
      // Fix the values returned by the stubs for this scenario
      existsSyncSpy.mockReturnValue(false);
      readFileSyncSpy.mockReturnValue();

      // Invoke the function to be tested
      try {
        const allAccountEnvProps = await getAllAccountEnvProps('/path/to');

        // Returned object should be undefined
        expect(allAccountEnvProps).toBeUndefined();

        // Force an error here, meaning that it should not have gotten to this point
        expect(1).toBe(2);
      } catch (error) {
        // Expect existsSync to have been called once with hard-coded env file path as first param,
        // while readFileSync should not have been called
        expect(existsSyncSpy.mock.calls.length).toBe(1);
        expect(existsSyncSpy.mock.calls[0][0]).toBe(
          getAccountEnvPropsFilePath('/path/to')
        );
        expect(readFileSyncSpy.mock.calls.length).toBe(0);
        if (error instanceof Error) {
          // Expected error message
          expect(error.message).toContain(
            `${getAccountEnvPropsFilePath('/path/to')} not found`
          );
        }
      }
    });

    test('Scenario 2: Local env props file exists', async () => {
      // Fix the values returned by the stubs for this scenario
      existsSyncSpy.mockReturnValue(true);

      readFileSyncSpy.mockReturnValue(JSON.stringify(BOGUS_ACCOUNT_ENV_PROPS));

      // Invoke the function to be tested
      const allAccountEnvProps = await getAllAccountEnvProps('/path/to');

      // Expect both existsSync and readFileSync to have been called once with hard-coded account
      // env file path as first param
      expect(existsSyncSpy.mock.calls.length).toBe(1);
      expect(existsSyncSpy.mock.calls[0][0]).toBe(
        getAccountEnvPropsFilePath('/path/to')
      );
      expect(readFileSyncSpy.mock.calls.length).toBe(1);
      expect(readFileSyncSpy.mock.calls[0][0]).toBe(
        getAccountEnvPropsFilePath('/path/to')
      );

      // Expect that we get the all account env props object back out
      expect(allAccountEnvProps).toStrictEqual(BOGUS_ACCOUNT_ENV_PROPS);
    });

    test('Scenario 3: Testing for real account env json file', async () => {
      const ROOT_DIR = join(__dirname, '../..');

      // Restore the stubs immediately as we are testing with the real account env json file
      existsSyncSpy.mockRestore();
      readFileSyncSpy.mockRestore();

      // Invoke the function to be tested in order to see what it finds
      const allAccountEnvProps = await getAllAccountEnvProps(ROOT_DIR);

      // Get the content from the file from here so we can compare
      const foundAllAccountEnvProps = JSON.parse(
        fs.readFileSync(`${ROOT_DIR}/account-env.json`, {
          encoding: 'utf-8'
        })
      );

      // Content should be the same (minus the function(s))
      expect(allAccountEnvProps.tooling).toStrictEqual(
        foundAllAccountEnvProps.tooling
      );
      expect(allAccountEnvProps.qa).toStrictEqual(foundAllAccountEnvProps.qa);
      expect(allAccountEnvProps.prod).toStrictEqual(
        foundAllAccountEnvProps.prod
      );
    });

    test('Scenario 4: Test account env lookup by name', async () => {
      // Fix the values returned by the stubs for this scenario
      existsSyncSpy.mockReturnValue(true);
      readFileSyncSpy.mockReturnValue(JSON.stringify(BOGUS_ACCOUNT_ENV_PROPS));

      // Invoke the function to be tested
      const allAccountEnvProps = await getAllAccountEnvProps('/path/to');
      const result = getAccountEnvPropsForName(allAccountEnvProps, DEV_NAME);

      // Expect that we get the preprod env props out
      expect(result.env.account).toBe(PREPROD_ACCOUNT);
      expect(result.env.region).toBe(PREPROD_REGION);
    });

    test('Scenario 5: Test unknown account env name', async () => {
      const BOGUS_ENV = 'THIS-IS-NOT-PRESENT';
      try {
        // Fix the values returned by the stubs for this scenario
        existsSyncSpy.mockReturnValue(true);
        readFileSyncSpy.mockReturnValue(
          JSON.stringify(BOGUS_ACCOUNT_ENV_PROPS)
        );

        // Invoke the function to be tested
        const allAccountEnvProps = await getAllAccountEnvProps('/path/to');
        const result = getAccountEnvPropsForName(allAccountEnvProps, BOGUS_ENV);
        throw new Error('expected exception');
      } catch (e) {
        expect((e as unknown as Error).message).toContain(BOGUS_ENV);
      }
    });
    // test('bogus', () => {
    //   expect(1).toBe(0);
    // });
  });
});

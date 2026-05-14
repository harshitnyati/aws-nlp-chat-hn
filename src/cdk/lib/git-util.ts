import { exec } from 'child_process';

// ------------------------------------------------------------------------------------------------
//  This module is for setup/configuration. There is one primary function exposed, getBranch().
//  This function returns the currently checked out Git branch in the runtime environment.
// ------------------------------------------------------------------------------------------------

/**
 * Return the currently checked out GIT branch in the Javascript runtime environment.
 */
export async function getCommitId(): Promise<string> {
  if (process.env.CI_COMMIT_SHA) {
    return new Promise<string>((resolve, reject) => {
      if (process.env.CI_COMMIT_SHA) {
        resolve(`${process.env.CI_COMMIT_SHA}`);
      } else {
        reject(new Error('CI_COMMIT_SHA not available'));
      }
    });
  }
  return new Promise<string>((resolve, reject) => {
    exec('git rev-parse HEAD', (err, stdout) => {
      if (err) {
        if (err.message.indexOf('not a git repository') >= 0) {
          resolve('main'); // Pretend it's just main
        } else {
          reject(new Error(`getBranch Error: <<${err}>>`));
        }
      } else if (typeof stdout === 'string') {
        resolve(stdout.trim());
      } else {
        reject(new Error('getBranch unknown response type'));
      }
    });
  });
}

module.exports = {
  preset: "ts-jest",
  testEnvironment: "node",
  clearMocks: true,
  collectCoverage: true,
  coverageReporters: [
    "json",
    "lcov",
    "clover",
    "cobertura",
    "text"
  ],
  coverageDirectory: "coverage",
  coveragePathIgnorePatterns: [
    "/node_modules/",
    "/dist/"
  ],
  testPathIgnorePatterns: [
    "/node_modules/",
    "/dist/"
  ],
  watchPathIgnorePatterns: [
    "/node_modules/",
    "/dist/"
  ],
  reporters: [
    "default",
  ],
};

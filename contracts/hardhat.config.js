require("@nomicfoundation/hardhat-toolbox");

// No network deployment or keys. Gas report goes to a git-ignored file, nothing on the console.
module.exports = {
  solidity: { version: "0.8.28", settings: { optimizer: { enabled: true, runs: 200 }, evmVersion: "cancun" } },
  gasReporter: { enabled: true, outputFile: "gas-report.txt", noColors: true },
};

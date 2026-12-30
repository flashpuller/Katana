// `npm start` (ng serve) shows the window's page in a browser at http://localhost:4200, rebuilt on every change.
// Its requests to the katana server come through here, with the server's access cookie added. Start the server
// first, with a token of your own, and give `npm start` the same one (see ui/README.md):
//   KATANA_APP_TOKEN=dev python agent/local_agent.py --app --serve --port 3177
const port = process.env.KATANA_PORT || '3177';
const token = process.env.KATANA_APP_TOKEN || 'dev';

export default {
  '/api': {
    target: `http://127.0.0.1:${port}`,
    headers: { Cookie: `mxapp=${token}` },
  },
};

import { isLocalCommand } from './local-command';

describe('isLocalCommand', () => {
  it('knows katana\'s own commands, and only as the whole first word', () => {
    expect(['hi', '/context', '/compact now', '/contextual', 'and /undo'].map(isLocalCommand)).toEqual([
      false,
      true,
      true,
      false,
      false,
    ]);
  });
});

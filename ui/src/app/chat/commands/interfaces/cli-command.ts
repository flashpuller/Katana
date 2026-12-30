/** A command of the chat's folder the agent knows: a skill, or a custom command of .katana/commands. */
export interface CliCommand {
  name: string;
  /** What it is for, as its file says (written for the model). */
  description: string;
  kind: 'skill' | 'command';
}

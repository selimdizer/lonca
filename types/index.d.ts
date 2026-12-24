declare module 'claude-code' {
  interface PluginState {
    lonca: {
      /** The folded messages a person has opened, as `<row id>:<position in the row>`. */
      openMessages: string[]
    }
  }
}

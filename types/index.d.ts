declare module 'claude-code' {
  interface PluginState {
    lonca: {
      /** The ids of the message rows a person has pressed an odd number of times: open where they start folded, and the other way round. Of the digest box: `<row>:<item or group>`. */
      toggledMessages: string[]
    }
  }
}

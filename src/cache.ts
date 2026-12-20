// Per mounted app, never in persistent browser storage.
export function cacheFor<T>(load: () => Promise<T>, ttl: number) {
  let value: T | undefined
  let expires = 0
  let pending: Promise<T> | undefined
  return {
    peek: () => value,
    clear() {
      value = pending = undefined
      expires = 0
    },
    get(force = false): Promise<T> {
      if (pending) return pending
      if (!force && value !== undefined && Date.now() < expires)
        return Promise.resolve(value)
      expires = 0
      const request = load()
        .then((data) => {
          if (pending === request) {
            value = data
            expires = Date.now() + ttl
          }
          return data
        })
        .finally(() => {
          if (pending === request) pending = undefined
        })
      pending = request
      return request
    },
  }
}

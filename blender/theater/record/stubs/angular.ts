// The little of Angular that the replay's files name; nothing of it is used here
export class InjectionToken<T> { constructor(public name: string, public options?: T) {} }
export const inject = (): never => { throw new Error('nothing is injected outside the site'); };

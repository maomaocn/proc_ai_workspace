import { JSDOM } from 'jsdom'
import { afterAll } from 'vitest'

// Keep Web Storage browser-compatible when Node 25 also exposes file-backed storage globals.
const storageDOM = new JSDOM('', { url: 'http://localhost/' })
Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: storageDOM.window.localStorage })
Object.defineProperty(globalThis, 'sessionStorage', { configurable: true, value: storageDOM.window.sessionStorage })
afterAll(() => storageDOM.window.close())

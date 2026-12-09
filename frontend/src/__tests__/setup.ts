import '@testing-library/jest-dom/vitest'
import { afterEach } from 'vitest'
import { cleanup } from '@testing-library/react'
import { setToken } from '../services/api'
afterEach(() => { cleanup(); setToken(null) })

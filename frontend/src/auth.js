import { createContext, useContext } from 'react'

export const AuthContext = createContext({ user: null, signOut: () => {} })
export const useAuth = () => useContext(AuthContext)

export const roleNames = {
  dispatcher: 'Dispatcher',
  farm_manager: 'Farm manager',
  hub_operator: 'Hub operator',
  buyer: 'Buyer',
  driver: 'Driver',
}

export const can = {
  plan: (u) => ['dispatcher', 'farm_manager', 'hub_operator'].includes(u?.role),
  order: (u) => ['dispatcher', 'buyer'].includes(u?.role),
  manage: (u) => u?.role === 'dispatcher',
}

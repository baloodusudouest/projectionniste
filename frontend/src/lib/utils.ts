import { clsx, type ClassValue } from 'clsx'
import { extendTailwindMerge } from 'tailwind-merge'

// Les tailles de texte nommées de l'échelle commune (app.css, socle 0.13.0) : sans cette déclaration, tailwind-merge
// prend « text-petit » pour une couleur de texte et la supprime dès qu'une autre classe « text-… » la suit.
const twMerge = extendTailwindMerge({
  extend: {
    classGroups: {
      'font-size': [{ text: ['mini', 'petit', 'secondaire', 'courant', 'intertitre', 'grand', 'titre', 'affiche'] }],
    },
  },
})

/** Fusionne des classes Tailwind ; la dernière l'emporte en cas de conflit. */
export function cn(...classes: ClassValue[]) {
  return twMerge(clsx(classes))
}

// Types attendus par les composants shadcn-svelte
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type WithoutChild<T> = T extends { child?: any } ? Omit<T, 'child'> : T
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type WithoutChildren<T> = T extends { children?: any } ? Omit<T, 'children'> : T
export type WithoutChildrenOrChild<T> = WithoutChildren<WithoutChild<T>>
export type WithElementRef<T, U extends HTMLElement = HTMLElement> = T & { ref?: U | null }

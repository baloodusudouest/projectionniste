<script lang="ts" module>
	import { type VariantProps, tv } from "tailwind-variants";
	import { cn, type WithElementRef } from "$lib/utils.js";
	import type { HTMLAnchorAttributes, HTMLButtonAttributes } from "svelte/elements";

	// Socle 0.17.0 (format.md § 12) : un seul composant de bouton pour toute l'appli.
	// - La couleur dit le type de geste : valider (vert, coche, fond plein), relancer (orange), supprimer (rouge),
	//   les autres neutres. Le pourtour de TOUS les boutons est à la couleur de l'appli (1 px, --app).
	// - `attente` : le bouton attend une modification (« Enregistrer » tant que rien n'a changé) : pourtour seul,
	//   jamais un bouton plein grisé. Il reste atteignable au clavier et ne fait rien.
	// - Une seule hauteur pour toute l'appli (--hauteur-bouton : 44 px sur écran tactile, 40 px sur PC).
	// - Tailles de texte : l'échelle commune seulement (text-secondaire…), jamais une taille au jugé.
	export const buttonVariants = tv({
		base: "focus-visible:border-ring focus-visible:ring-ring/50 aria-invalid:ring-destructive/20 dark:aria-invalid:ring-destructive/40 aria-invalid:border-destructive dark:aria-invalid:border-destructive/50 rounded-lg border border-primary bg-clip-padding text-secondaire font-medium focus-visible:ring-3 aria-invalid:ring-3 active:not-aria-[haspopup]:translate-y-px [&_svg:not([class*='size-'])]:size-4 group/button inline-flex shrink-0 items-center justify-center whitespace-nowrap transition-all outline-none select-none disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:shrink-0",
		variants: {
			variant: {
				default: "bg-primary text-primary-foreground hover:bg-primary/80",
				outline: "bg-background hover:bg-muted hover:text-foreground dark:bg-input/30 dark:hover:bg-input/50 aria-expanded:bg-muted aria-expanded:text-foreground",
				secondary: "bg-secondary text-secondary-foreground hover:bg-[color-mix(in_oklch,var(--secondary),var(--foreground)_5%)] aria-expanded:bg-secondary aria-expanded:text-secondary-foreground",
				ghost: "hover:bg-muted hover:text-foreground dark:hover:bg-muted/50 aria-expanded:bg-muted aria-expanded:text-foreground",
				// Famille Valider : vert, fond plein, coche (ajoutée par le composant)
				valider: "bg-valide text-valide-foreground hover:bg-valide/85",
				// Famille Relancer : orange
				relancer: "bg-relancer/15 text-relancer hover:bg-relancer/25 focus-visible:ring-relancer/30",
				// Famille Supprimer : rouge (tout geste qui efface ; sur écran à la souris, voir BoutonMaintenu)
				supprimer: "bg-destructive/10 hover:bg-destructive/20 focus-visible:ring-destructive/20 dark:focus-visible:ring-destructive/40 dark:bg-destructive/20 text-destructive dark:hover:bg-destructive/30",
				destructive: "bg-destructive/10 hover:bg-destructive/20 focus-visible:ring-destructive/20 dark:focus-visible:ring-destructive/40 dark:bg-destructive/20 text-destructive dark:hover:bg-destructive/30",
				link: "border-transparent text-app-texte underline-offset-4 hover:underline",   // 0.17.3 : un lien n'a pas de pourtour
			},
			// Attend une modification : pourtour seul (placé après `variant` pour l'emporter sur le fond plein)
			attente: {
				true: "cursor-default bg-transparent text-foreground hover:bg-transparent dark:bg-transparent dark:hover:bg-transparent",
				false: "",
			},
			size: {
				default: "h-(--hauteur-bouton) gap-1.5 px-4 has-data-[icon=inline-end]:pr-3 has-data-[icon=inline-start]:pl-3",
				xs: "h-(--hauteur-bouton) gap-1.5 px-3 in-data-[slot=button-group]:rounded-lg",
				sm: "h-(--hauteur-bouton) gap-1.5 px-3 in-data-[slot=button-group]:rounded-lg",
				lg: "h-(--hauteur-bouton) gap-1.5 px-4 has-data-[icon=inline-end]:pr-3 has-data-[icon=inline-start]:pl-3",
				icon: "size-(--hauteur-bouton)",
				"icon-xs": "size-(--hauteur-bouton) in-data-[slot=button-group]:rounded-lg",
				"icon-sm": "size-(--hauteur-bouton) in-data-[slot=button-group]:rounded-lg",
				"icon-lg": "size-(--hauteur-bouton)",
			},
		},
		defaultVariants: {
			variant: "default",
			attente: false,
			size: "default",
		},
	}, {
		// tailwind-merge doit connaître l'échelle commune, sinon « text-secondaire » passerait pour une couleur
		twMergeConfig: {
			extend: {
				classGroups: {
					"font-size": [{ text: ["mini", "petit", "secondaire", "courant", "intertitre", "grand", "titre", "affiche"] }],
				},
			},
		},
	});

	export type ButtonVariant = VariantProps<typeof buttonVariants>["variant"];
	export type ButtonSize = VariantProps<typeof buttonVariants>["size"];

	export type ButtonProps = WithElementRef<HTMLButtonAttributes> &
		WithElementRef<HTMLAnchorAttributes> & {
			variant?: ButtonVariant;
			size?: ButtonSize;
			/** Attend une modification : pourtour seul, ne fait rien tant que c'est vrai. */
			attente?: boolean;
			/** Famille « valider » : retire la coche ajoutée d'office. */
			sansCoche?: boolean;
		};
</script>

<script lang="ts">
	import Check from "@lucide/svelte/icons/check";

	let {
		class: className,
		variant = "default",
		size = "default",
		attente = false,
		sansCoche = false,
		ref = $bindable(null),
		href = undefined,
		type = "button",
		disabled,
		onclick,
		children,
		...restProps
	}: ButtonProps = $props();

	// En attente d'une modification, le clic et la validation du formulaire ne font rien.
	function clic(e: MouseEvent & { currentTarget: EventTarget & HTMLElement }) {
		if (attente) {
			e.preventDefault();
			e.stopPropagation();
			return;
		}
		(onclick as ((e: MouseEvent) => void) | undefined)?.(e);
	}
</script>

{#if href}
	<a
		bind:this={ref}
		data-slot="button"
		class={cn(buttonVariants({ variant, size, attente }), className)}
		href={disabled ? undefined : href}
		aria-disabled={disabled || attente ? true : undefined}
		role={disabled ? "link" : undefined}
		tabindex={disabled ? -1 : undefined}
		onclick={clic}
		{...restProps}
	>
		{#if variant === "valider" && !sansCoche}<Check aria-hidden="true" />{/if}
		{@render children?.()}
	</a>
{:else}
	<button
		bind:this={ref}
		data-slot="button"
		class={cn(buttonVariants({ variant, size, attente }), className)}
		{type}
		{disabled}
		aria-disabled={attente ? true : undefined}
		onclick={clic}
		{...restProps}
	>
		{#if variant === "valider" && !sansCoche}<Check aria-hidden="true" />{/if}
		{@render children?.()}
	</button>
{/if}

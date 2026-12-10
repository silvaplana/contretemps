import Alertes from './Alertes.jsx'
import BandeauAlertes from './BandeauAlertes.jsx'

// Déclaration du module Alertes (spec/core.md §9 bis, spec/modules/alertes.md) :
// pas d'onglet ; une section d'Admin › École, sous Administrateurs (`ecoleSection`),
// et les bandeaux du canal « Appli » en haut de l'appli, pour les admins (`banner`).
export default {
  key: 'alerts',
  tabs: [],
  ecoleSection: Alertes,
  banner: BandeauAlertes,
}

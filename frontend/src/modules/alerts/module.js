import Alertes from './Alertes.jsx'

// Déclaration du module Alertes (spec/core.md §9 bis, spec/modules/alertes.md) :
// pas d'onglet ; une section d'Admin › École, sous Administrateurs (`ecoleSection`).
export default {
  key: 'alerts',
  tabs: [],
  ecoleSection: Alertes,
}

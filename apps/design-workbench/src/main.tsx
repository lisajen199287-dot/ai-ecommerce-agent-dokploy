import {account} from './identity';
import {PermissionGate,watchIdentity} from './components/Account';
import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import './styles.css';
import './workspaces.css';
import './data-workspace.css';
import './reply-workspace.css';
import './handoff-workspace.css';
import './interaction-workspace.css';
import './understanding-workspace.css';
import './shell.css';
import './workspace-layout.css';
import './overview.css';

watchIdentity();
createRoot(document.getElementById('root')!).render(
  <React.StrictMode>{account?.role==='pending'?<PermissionGate user={account}/>:<App />}</React.StrictMode>,
);

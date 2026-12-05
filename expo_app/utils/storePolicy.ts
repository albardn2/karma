import { Platform } from 'react-native';

/**
 * Whether the app may sign up a company and show what it is billed.
 *
 * Companies subscribe to Karma outside the app. App Store guideline 3.1.1 treats
 * signing up a company, and showing its subscription and charges, as access to a
 * purchase mechanism other than In-App Purchase, so the iOS build only signs in
 * users of companies that already exist. It must not point to the website for
 * sign-up either. Android and the web keep both.
 */
export const COMPANY_ACCOUNTS_IN_APP = Platform.OS !== 'ios';

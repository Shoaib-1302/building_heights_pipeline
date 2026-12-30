/**
 * AGT Intelligence - Building Heights Data folder structure
 *
 * Creates:
 *   AGT Building Heights Data (new, in My Drive)
 *     ├── Tier 1 - Metros & Top Hubs
 *     │     ├── Ahmedabad
 *     │     ├── Mumbai
 *     │     └── ...
 *     ├── Tier 2 - Emerging Cities
 *     ├── Tier 3 - Developing Cities
 *     └── Tier 4 - Regional Towns
 *
 * Safe to re-run: existing folders are reused, not duplicated.
 */

// Top-level folder is created from scratch in your own My Drive
const ROOT_FOLDER_NAME = 'AGT Building Heights Data';

// Set to true if you also want a "Building Heights Data" subfolder inside every city folder.
const ADD_BUILDING_HEIGHTS_SUBFOLDER = false;
const BUILDING_HEIGHTS_FOLDER_NAME = 'Building Heights Data';

const TIERS = {
  'Tier 1 - Metros & Top Hubs': [
    'Visakhapatnam', 'Guwahati', 'Patna', 'Raipur', 'Ahmedabad', 'Surat',
    'Faridabad', 'Ranchi', 'Bengaluru', 'Thiruvananthapuram', 'Kochi',
    'Indore', 'Bhopal', 'Mumbai', 'Pune', 'Nagpur', 'Bhubaneswar',
    'Ludhiana', 'Jaipur', 'Chennai', 'Hyderabad', 'Delhi', 'Lucknow',
    'Kanpur', 'Kolkata'
  ],
  'Tier 2 - Emerging Cities': [
    'Vijayawada', 'Guntur', 'Silchar', 'Gaya', 'Bhilai', 'Vadodara',
    'Rajkot', 'Gurugram', 'Shimla', 'Jamshedpur', 'Dhanbad', 'Mysuru',
    'Hubballi', 'Kozhikode', 'Thrissur', 'Jabalpur', 'Nashik',
    'Aurangabad', 'Cuttack', 'Amritsar', 'Jalandhar', 'Jodhpur', 'Kota',
    'Coimbatore', 'Madurai', 'Warangal', 'Chandigarh', 'Srinagar', 'Agra',
    'Varanasi', 'Dehradun', 'Asansol', 'Siliguri'
  ],
  'Tier 3 - Developing Cities': [
    'Rajahmundry', 'Itanagar', 'Dibrugarh', 'Hajipur', 'Bilaspur', 'Panaji',
    'Gandhinagar', 'Bhavnagar', 'Rohtak', 'Mandi', 'Deoghar', 'Udupi',
    'Kollam', 'Gwalior', 'Ujjain', 'Ratnagiri', 'Imphal', 'Shillong',
    'Aizawl', 'Dimapur', 'Rourkela', 'Bathinda', 'Udaipur', 'Bikaner',
    'Gangtok', 'Salem', 'Erode', 'Nizamabad', 'Agartala', 'Port Blair',
    'Etawah', 'Mathura', 'Roorkee', 'Kalyani'
  ],
  'Tier 4 - Regional Towns': [
    'Chilakaluripet', 'Tawang', 'Jorhat', 'Buxar', 'Dantewada', 'Margao',
    'Dwarka', 'Pehowa', 'Dalhousie', 'Gumla', 'Gokarna', 'Munnar', 'Datia',
    'Matheran', 'Ukhrul', 'Cherrapunji', 'Champhai', 'Mokokchung', 'Konark',
    'Kapurthala', 'Banswara', 'Namchi', 'Kodaikanal', 'Bhongir',
    'Udaipur (Tripura)', 'Leh', 'Pahalgam', 'Kasganj', 'Almora',
    'Bhadreswar'
  ]
};

function createCityFolders() {
  const root = getOrCreateFolder_(DriveApp.getRootFolder(), ROOT_FOLDER_NAME);
  Logger.log('Root folder ready: ' + root.getUrl());
  let created = 0;

  Object.keys(TIERS).forEach(function (tierName) {
    const tierFolder = getOrCreateFolder_(root, tierName);

    TIERS[tierName].forEach(function (city) {
      const cityFolder = getOrCreateFolder_(tierFolder, city);
      if (ADD_BUILDING_HEIGHTS_SUBFOLDER) {
        getOrCreateFolder_(cityFolder, BUILDING_HEIGHTS_FOLDER_NAME);
      }
      created++;
    });
    Logger.log('Done: ' + tierName + ' (' + TIERS[tierName].length + ' cities)');
  });

  Logger.log('Finished. City folders processed: ' + created);
}

function getOrCreateFolder_(parent, name) {
  const existing = parent.getFoldersByName(name);
  return existing.hasNext() ? existing.next() : parent.createFolder(name);
}
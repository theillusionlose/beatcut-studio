import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useState } from 'react';

import { Colors } from '@/constants/theme';

export default function RootLayout() {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: 1,
            staleTime: 5_000,
          },
        },
      }),
  );

  return (
    <QueryClientProvider client={queryClient}>
      <StatusBar style="light" />
      <Stack
        screenOptions={{
          headerStyle: { backgroundColor: Colors.bg },
          headerTintColor: Colors.text,
          headerTitleStyle: { fontWeight: '700' },
          contentStyle: { backgroundColor: Colors.bg },
        }}
      >
        <Stack.Screen name="index" options={{ title: 'BeatCut Studio' }} />
        <Stack.Screen name="create" options={{ title: 'ახალი კლიპი' }} />
        <Stack.Screen name="project/[id]" options={{ title: 'სცენების სტუდია' }} />
        <Stack.Screen name="render/[id]" options={{ title: 'რენდერი და ექსპორტი' }} />
      </Stack>
    </QueryClientProvider>
  );
}
